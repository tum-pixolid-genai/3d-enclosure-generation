"""Verify whether a Raspberry Pi 4 fits a given enclosure, and whether the enclosure is printable.

Works on any enclosure, not only the ones our pipeline generates:
STEP (.step/.stp) or STL (.stl), in any position and orientation around the Z axis.
The enclosure must stand upright (floor at the bottom, opening or lid at the top).

Usage (from the repository root):
    python -m verification.verify_enclosure ENCLOSURE --board raspberry-pi-4.step
        [--lid LID] [--out report_folder]

Reuses the collision, PCB and mounting-hole helpers in geometry/assembly_verification.py.
Every result says what was measured; nothing here is a physical fit certificate.
"""

import argparse
import json
import math
import time
from pathlib import Path

import cadquery as cq
import numpy as np
import trimesh
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing
from OCP.ShapeFix import ShapeFix_Solid
from OCP.StlAPI import StlAPI_Reader
from OCP.TopAbs import TopAbs_SHELL
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS, TopoDS_Shape

from geometry.assembly_verification import (
    detect_collision,
    extract_step_mounting_holes,
    find_pcb_solid,
    load_board_step,
    validate_cad_geometry,
)
from geometry.board_data import get_board_data
from geometry.checks import MIN_WALL_THICKNESS_MM

# ---------------------------------------------------------------------------
# Rules. Values are common FDM guidelines for a 0.4 mm nozzle, not standards:
# tune them to the printer that will actually be used.
# ---------------------------------------------------------------------------
RULES = {
    "collision_tolerance_mm3": 0.01,      # overlap below this counts as touching
    "hole_alignment_tolerance_mm": 0.3,   # board hole vs enclosure hole centre
    "lid_hole_tolerance_mm": 0.3,         # lid hole vs enclosure hole centre
    "wall_fail_below_mm": MIN_WALL_THICKNESS_MM,  # 1.2 mm, 3 extrusion lines: same minimum as
                                                  # the generator and backend (geometry/checks.py)
    "wall_warn_below_mm": 1.6,            # 4 extrusion lines
    # Local thinning (only next to an opening, or only at one height such as a joint lip):
    # the rest of the wall is fine, so the limit is lower. Below 2 extrusion lines a feature
    # has no inner and outer perimeter left and breaks easily.
    "local_wall_fail_below_mm": 0.8,      # 2 extrusion lines
    "local_wall_warn_below_mm": MIN_WALL_THICKNESS_MM,
    "halves_overlap_tolerance_mm3": 0.01, # split cases: lower and upper half must not overlap
    "clearance_fail_below_mm": 0.3,       # board edge to inner wall
    "clearance_warn_below_mm": 1.0,       # 1 mm: empirical reference from Pixolid
    "bridge_fail_below_mm": 1.2,          # material left above a connector opening
    "build_volume_mm": (220.0, 220.0, 250.0),
    "overhang_angle_deg": 45.0,
}

SCREW_HOLE_RADIUS_RANGE_MM = (0.75, 1.75)  # M1.6 to M3 holes, vertical
PI4_HOLES_RAW = [(3.5, 3.5), (3.5, 52.5), (61.5, 3.5), (61.5, 52.5)]

# Connector names for the Raspberry Pi 4 reference STEP (Innerscene, CC0),
# keyed by side and the connector's centre along that side in raw STEP coordinates.
PI4_CONNECTOR_NAMES = [
    ("y-", 11.2, "USB-C power"),
    ("y-", 26.0, "micro-HDMI 0"),
    ("y-", 39.5, "micro-HDMI 1"),
    ("y-", 54.0, "audio jack"),
    ("x+", 9.0, "USB 2.0 / 3.0 (lower pair)"),
    ("x+", 27.0, "USB 2.0 / 3.0 (upper pair)"),
    ("x+", 45.75, "Ethernet"),
]


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------
def load_model(path):
    """Load a STEP or STL file as a CadQuery Workplane holding one or more solids."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in (".step", ".stp"):
        return cq.importers.importStep(str(path)), "step"
    if suffix == ".stl":
        raw = TopoDS_Shape()
        if not StlAPI_Reader().Read(raw, str(path)):
            raise ValueError(f"Could not read STL file: {path}")
        sewing = BRepBuilderAPI_Sewing(1e-3)
        sewing.Add(raw)
        sewing.Perform()
        sewed = sewing.SewedShape()
        maker = BRepBuilderAPI_MakeSolid()
        explorer = TopExp_Explorer(sewed, TopAbs_SHELL)
        while explorer.More():
            maker.Add(TopoDS.Shell_s(explorer.Current()))
            explorer.Next()
        fix = ShapeFix_Solid(maker.Solid())
        fix.Perform()
        return cq.Workplane("XY").add(cq.Solid(fix.Solid())), "stl"
    raise ValueError(f"Unsupported file type {suffix}: use .step, .stp or .stl")


def to_mesh(model):
    """Triangle mesh of a model, used for ray-based thickness and clearance measurements."""
    shapes = model.vals()
    compound = shapes[0] if len(shapes) == 1 else cq.Compound.makeCompound(shapes)
    vertices, triangles = compound.tessellate(0.02, 0.2)
    return trimesh.Trimesh(
        vertices=np.array([v.toTuple() for v in vertices]),
        faces=np.array(triangles),
        process=True,
    )


def _bbox(model):
    shapes = model.vals()
    compound = shapes[0] if len(shapes) == 1 else cq.Compound.makeCompound(shapes)
    return compound.BoundingBox()


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------
def find_vertical_holes(model, radius_range=SCREW_HOLE_RADIUS_RANGE_MM):
    """Centres of vertical cylindrical faces in the screw-hole size range (STEP only)."""
    holes = []
    for solid in model.solids().vals():
        for face in solid.Faces():
            if face.geomType() != "CYLINDER":
                continue
            cylinder = BRepAdaptor_Surface(face.wrapped).Cylinder()
            radius = cylinder.Radius()
            if not radius_range[0] <= radius <= radius_range[1]:
                continue
            if abs(cylinder.Axis().Direction().Z()) < 0.999:
                continue
            loc = cylinder.Axis().Location()
            fb = face.BoundingBox()
            if not any(math.hypot(loc.X() - h["x"], loc.Y() - h["y"]) < 0.05 for h in holes):
                holes.append({"x": loc.X(), "y": loc.Y(), "r": radius,
                              "z_min": fb.zmin, "z_max": fb.zmax})
            else:
                for h in holes:
                    if math.hypot(loc.X() - h["x"], loc.Y() - h["y"]) < 0.05:
                        h["z_min"] = min(h["z_min"], fb.zmin)
                        h["z_max"] = max(h["z_max"], fb.zmax)
    return holes


def _rotate_xy(point, angle_deg):
    a = math.radians(angle_deg)
    x, y = point
    return (x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a))


def _place(model, angle_deg, translation):
    placed = model.rotate((0, 0, 0), (0, 0, 1), angle_deg) if angle_deg else model
    return placed.translate(translation)


def _support_height(enclosure, footprint_xy, enclosure_box):
    """Highest top of the material that rises from the floor under the PCB footprint.

    The PCB is lowered onto whatever is under it: standoffs, or the floor if there are none.
    The footprint is shrunk so that walls next to the board are not mistaken for supports.
    """
    xs = [p[0] for p in footprint_xy]
    ys = [p[1] for p in footprint_xy]
    height = enclosure_box.zmax - enclosure_box.zmin + 2
    prism = (cq.Workplane("XY")
             .box(max(xs) - min(xs), max(ys) - min(ys), height)
             .translate(((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2,
                         (enclosure_box.zmax + enclosure_box.zmin) / 2)))
    solids = enclosure.intersect(prism).solids().vals()
    if not solids:
        return None
    lowest = min(s.BoundingBox().zmin for s in solids)
    connected = [s for s in solids if s.BoundingBox().zmin <= lowest + 0.5]
    return max(s.BoundingBox().zmax for s in connected)


def _pcb_footprint(pcb_box, angle, translation, shrink=1.5):
    corners = [(pcb_box.xmin + shrink, pcb_box.ymin + shrink),
               (pcb_box.xmax - shrink, pcb_box.ymin + shrink),
               (pcb_box.xmin + shrink, pcb_box.ymax - shrink),
               (pcb_box.xmax - shrink, pcb_box.ymax - shrink)]
    out = []
    for c in corners:
        rx, ry = _rotate_xy(c, angle)
        out.append((rx + translation[0], ry + translation[1]))
    return out


# ---------------------------------------------------------------------------
# Placement: where does the board sit in this enclosure?
# ---------------------------------------------------------------------------
def placement_candidates(enclosure, enclosure_box, pcb_box, board_holes, enclosure_holes):
    """XY placements to try. Preferred: board holes matched to enclosure screw holes."""
    candidates = []
    for angle in (0, 90, 180, 270):
        rotated = [_rotate_xy(p, angle) for p in board_holes]
        for anchor in enclosure_holes:
            t = (anchor["x"] - rotated[0][0], anchor["y"] - rotated[0][1])
            deviations = []
            for p in rotated:
                target = (p[0] + t[0], p[1] + t[1])
                nearest = min(math.hypot(target[0] - h["x"], target[1] - h["y"])
                              for h in enclosure_holes)
                deviations.append(nearest)
            if max(deviations) <= 1.0:
                key = (angle, round(t[0], 2), round(t[1], 2))
                if not any((c["angle"], round(c["xy"][0], 2), round(c["xy"][1], 2)) == key
                           for c in candidates):
                    candidates.append({"method": "screw-hole pattern", "angle": angle,
                                       "xy": t, "hole_fit_mm": max(deviations)})
    if candidates:
        return candidates

    # Fallback: centre the PCB, long side along the enclosure's long side.
    centre = ((pcb_box.xmin + pcb_box.xmax) / 2, (pcb_box.ymin + pcb_box.ymax) / 2)
    ex = (enclosure_box.xmin + enclosure_box.xmax) / 2
    ey = (enclosure_box.ymin + enclosure_box.ymax) / 2
    long_x = enclosure_box.xlen >= enclosure_box.ylen
    for angle in ((0, 180) if long_x else (90, 270)):
        rc = _rotate_xy(centre, angle)
        candidates.append({"method": "centred (no screw-hole pattern found)", "angle": angle,
                           "xy": (ex - rc[0], ey - rc[1]), "hole_fit_mm": None})
    return candidates


def place_board(enclosure, board, board_data, enclosure_holes):
    enclosure_box = _bbox(enclosure)
    _, pcb = find_pcb_solid(board, board_data)
    if pcb is None:
        raise ValueError("The PCB could not be identified in the board STEP file.")
    pcb_box = pcb.BoundingBox()
    holes = extract_step_mounting_holes(board, board_data)["holes"]
    board_holes = [(h["x_mm"], h["y_mm"]) for h in holes] or PI4_HOLES_RAW

    tried = []
    for cand in placement_candidates(enclosure, enclosure_box, pcb_box,
                                     board_holes, enclosure_holes):
        footprint = _pcb_footprint(pcb_box, cand["angle"], cand["xy"])
        support = _support_height(enclosure, footprint, enclosure_box)
        if support is None:
            z = enclosure_box.zmin - _bbox(board).zmin  # nothing under the board: rest on the base
            supported = False
        else:
            z = support - pcb_box.zmin
            supported = True
        translation = (cand["xy"][0], cand["xy"][1], z)
        placed = _place(board, cand["angle"], translation)
        collision = detect_collision(enclosure, placed, RULES["collision_tolerance_mm3"])
        # A board that ends up on top of a wall is not "in" the case: it must sit in the lower
        # half. (The Pi 4 hole pattern is a rectangle, so a 180-degree turn also matches the
        # holes and can put part of the board on a wall.)
        inside = z + pcb_box.zmin <= enclosure_box.zmin + 0.5 * enclosure_box.zlen
        tried.append({**cand, "translation": translation, "supported": supported,
                      "inside": inside,
                      "collision_mm3": collision["collision_volume_mm3"], "placed": placed})

    best = min(tried, key=lambda c: (not c["inside"], c["collision_mm3"],
                                     c["hole_fit_mm"] if c["hole_fit_mm"] is not None else 9))
    return best, tried, pcb_box, board_holes


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------
def colliding_parts(enclosure, placed_board, connectors, top_n=6):
    """Which board parts overlap the enclosure, largest first."""
    # One boolean for the whole board, then each overlap piece is traced back to the
    # board part whose bounding box contains it (much faster than one boolean per part).
    board_solids = placed_board.solids().vals()
    boxes = [s.BoundingBox() for s in board_solids]
    totals = {}
    for piece in enclosure.intersect(placed_board).solids().vals():
        volume = piece.Volume()
        if volume <= 1e-6:
            continue
        c = piece.Center()
        owners = [i for i, b in enumerate(boxes)
                  if b.xmin - 1e-3 <= c.x <= b.xmax + 1e-3 and b.ymin - 1e-3 <= c.y <= b.ymax + 1e-3
                  and b.zmin - 1e-3 <= c.z <= b.zmax + 1e-3]
        owner = min(owners, key=lambda i: boxes[i].xlen * boxes[i].ylen * boxes[i].zlen) if owners else -1
        totals.setdefault(owner, [0.0, c])
        totals[owner][0] += volume
    parts = []
    for index, (volume, c) in totals.items():
        if volume <= RULES["collision_tolerance_mm3"]:
            continue
        name = next((k["name"] for k in connectors if index in k["solids"]), None)
        parts.append({"board_solid": index, "part": name or "board part",
                      "overlap_mm3": round(volume, 3),
                      "at_mm": [round(c.x, 1), round(c.y, 1), round(c.z, 1)]})
    parts.sort(key=lambda p: -p["overlap_mm3"])
    return parts[:top_n]


def find_connectors(board, pcb_box, min_outside_mm=0.3):
    """Board parts that stick out past the PCB edge: the connectors a plug goes into."""
    sides = {"x-": [], "x+": [], "y-": [], "y+": []}
    for index, solid in enumerate(board.solids().vals()):
        b = solid.BoundingBox()
        for side, outside, width in (
            ("x-", pcb_box.xmin - b.xmin, b.ylen), ("x+", b.xmax - pcb_box.xmax, b.ylen),
            ("y-", pcb_box.ymin - b.ymin, b.xlen), ("y+", b.ymax - pcb_box.ymax, b.xlen),
        ):
            if outside > min_outside_mm and width >= 3.0 and b.zlen >= 2.5:
                sides[side].append((index, b))
    connectors = []
    for side, items in sides.items():
        for index, b in items:
            inside_other = any(
                o is not b and o.xmin <= b.xmin and o.xmax >= b.xmax and o.ymin <= b.ymin
                and o.ymax >= b.ymax and o.zmin <= b.zmin and o.zmax >= b.zmax
                for _, o in items)
            if inside_other:
                continue
            centre = (b.ymin + b.ymax) / 2 if side.startswith("x") else (b.xmin + b.xmax) / 2
            name = next((n for s, c, n in PI4_CONNECTOR_NAMES
                         if s == side and abs(c - centre) < 2.5), f"connector on side {side}")
            members = [i for i, o in sides[side]
                       if o.xmin >= b.xmin - 1e-6 and o.xmax <= b.xmax + 1e-6
                       and o.ymin >= b.ymin - 1e-6 and o.ymax <= b.ymax + 1e-6
                       and o.zmin >= b.zmin - 1e-6 and o.zmax <= b.zmax + 1e-6]
            connectors.append({"name": name, "side": side, "box": b, "solids": members})
    return connectors


def connector_access(enclosure, lid, connectors, pcb_box, angle, translation, reach_mm=40.0):
    """Is the way into each connector free? A box the size of the connector face is
    extended from the PCB edge outwards; any enclosure (or lid) material in it blocks the plug."""
    results = []
    inset = 0.1
    for c in connectors:
        b = c["box"]
        if c["side"] == "x+":
            x0, x1, y0, y1 = pcb_box.xmax, b.xmax + reach_mm, b.ymin + inset, b.ymax - inset
        elif c["side"] == "x-":
            x0, x1, y0, y1 = b.xmin - reach_mm, pcb_box.xmin, b.ymin + inset, b.ymax - inset
        elif c["side"] == "y+":
            x0, x1, y0, y1 = b.xmin + inset, b.xmax - inset, pcb_box.ymax, b.ymax + reach_mm
        else:
            x0, x1, y0, y1 = b.xmin + inset, b.xmax - inset, b.ymin - reach_mm, pcb_box.ymin
        z0, z1 = b.zmin + inset, b.zmax - inset
        corridor = (cq.Workplane("XY").box(x1 - x0, y1 - y0, z1 - z0)
                    .translate(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)))
        corridor = _place(corridor, angle, translation)
        blocked = sum(s.Volume() for s in enclosure.intersect(corridor).solids().vals())
        if lid is not None:
            blocked += sum(s.Volume() for s in lid.intersect(corridor).solids().vals())
        results.append({"connector": c["name"], "side_on_board": c["side"],
                        "blocked_volume_mm3": round(blocked, 3),
                        "accessible": blocked <= RULES["collision_tolerance_mm3"]})
    return results


def mounting_check(enclosure_holes, board_holes, angle, translation, source):
    if source == "stl" or not enclosure_holes:
        return {"verifiable": False, "passed": None,
                "note": ("STL meshes carry no hole geometry, so screw holes cannot be matched."
                         if source == "stl" else "No screw holes found in the enclosure.")}
    matches = []
    for p in board_holes:
        rx, ry = _rotate_xy(p, angle)
        x, y = rx + translation[0], ry + translation[1]
        nearest = min(enclosure_holes, key=lambda h: math.hypot(x - h["x"], y - h["y"]))
        matches.append({"board_hole_mm": [round(x, 3), round(y, 3)],
                        "enclosure_hole_mm": [round(nearest["x"], 3), round(nearest["y"], 3)],
                        "deviation_mm": round(math.hypot(x - nearest["x"], y - nearest["y"]), 3)})
    worst = max(m["deviation_mm"] for m in matches)
    return {"verifiable": True, "passed": worst <= RULES["hole_alignment_tolerance_mm"],
            "max_deviation_mm": worst, "tolerance_mm": RULES["hole_alignment_tolerance_mm"],
            "holes": matches}


def lid_checks(lid, lid_source, enclosure, placed_board, enclosure_holes, used_holes):
    validity = validate_cad_geometry(lid, expected_solids=len(lid.solids().vals()))
    board_hit = detect_collision(lid, placed_board, RULES["collision_tolerance_mm3"])
    enclosure_hit = detect_collision(lid, enclosure, RULES["collision_tolerance_mm3"])
    result = {"geometry_valid": validity["geometry_valid"],
              "lid_board_collision_mm3": board_hit["collision_volume_mm3"],
              "lid_enclosure_collision_mm3": enclosure_hit["collision_volume_mm3"],
              "collision_free": not board_hit["collision_detected"]
              and not enclosure_hit["collision_detected"]}
    if lid_source == "stl":
        result.update({"fasteners_verifiable": False, "fasteners_aligned": None,
                       "fastener_note": "STL lid: screw holes cannot be matched."})
        return result
    lid_holes = find_vertical_holes(lid)
    free = [h for h in enclosure_holes
            if not any(math.hypot(h["x"] - u[0], h["y"] - u[1]) < 0.05 for u in used_holes)]
    if not lid_holes:
        result.update({"fasteners_verifiable": False, "fasteners_aligned": None,
                       "fastener_note": "No screw holes in the lid (snap fit or glued?)."})
        return result
    pairs = []
    for h in lid_holes:
        nearest = min(free, key=lambda e: math.hypot(h["x"] - e["x"], h["y"] - e["y"])) if free else None
        dev = math.hypot(h["x"] - nearest["x"], h["y"] - nearest["y"]) if nearest else None
        pairs.append({"lid_hole_mm": [round(h["x"], 3), round(h["y"], 3)],
                      "deviation_mm": round(dev, 3) if dev is not None else None})
    aligned = all(p["deviation_mm"] is not None
                  and p["deviation_mm"] <= RULES["lid_hole_tolerance_mm"] for p in pairs)
    result.update({"fasteners_verifiable": True, "fasteners_aligned": aligned,
                   "lid_hole_count": len(lid_holes), "lid_holes": pairs,
                   "tolerance_mm": RULES["lid_hole_tolerance_mm"]})
    return result


def _first_segments(mesh, origins, directions):
    """For each ray: list of (entry, exit, thickness_or_None) through material, nearest first.

    thickness is the wall thickness measured perpendicular to the wall. It is only given when
    the ray enters and leaves through two parallel faces; a ray that clips the corner of an
    opening enters through one face and leaves through a side face, which is not a wall
    thickness, so it gets None.
    """
    locations, index_ray, index_tri = mesh.ray.intersects_location(
        origins, directions, multiple_hits=True)
    segments = [[] for _ in range(len(origins))]
    per_ray = {}
    for loc, r, tri in zip(locations, index_ray, index_tri):
        d = float(np.dot(loc - origins[r], directions[r]))
        per_ray.setdefault(r, []).append((d, mesh.face_normals[tri]))
    for r, hits in per_ray.items():
        hits.sort(key=lambda h: h[0])
        cleaned = []
        for d, n in hits:
            if cleaned and abs(d - cleaned[-1][0]) < 1e-4:
                continue
            cleaned.append((d, n))
        for i in range(0, len(cleaned) - 1, 2):
            (d0, n0), (d1, n1) = cleaned[i], cleaned[i + 1]
            facing = abs(float(np.dot(n0, directions[r])))
            parallel = float(np.dot(n0, n1)) < -0.95 and facing > 0.5
            segments[r].append((d0, d1, (d1 - d0) * facing if parallel else None))
    return segments


WALL_LEVELS = (0.35, 0.55, 0.75, 0.92)   # sample heights, as a share of the part's height
WALL_STEP_DEG = 5


def wall_samples(mesh, centre_xy, part="case"):
    """Side wall thickness: horizontal rays from the board centre, every 5 degrees, at four
    heights. Each thin sample is classified, so that a whole wall that is too thin can be told
    apart from local thinning that the design may intend:

    - "one height only": at this angle the wall is thin at a single height and thicker at the
      others (e.g. a joint lip or a groove);
    - "opening edge": thin at several heights, but a ray within 10 degrees (at any height)
      passes through an opening, so the sample is on the rim of an opening (e.g. a stepped
      flare that makes room for plugs);
    - "whole wall": thin at two or more heights at the same angle, away from openings.
    Rays through openings find nothing and are skipped.
    """
    cx, cy = centre_xy
    zmin, zmax = mesh.bounds[0][2], mesh.bounds[1][2]
    n_ang = 360 // WALL_STEP_DEG
    origins, directions, keys = [], [], []
    for li, f in enumerate(WALL_LEVELS):
        z = zmin + f * (zmax - zmin)
        for ai in range(n_ang):
            a = math.radians(ai * WALL_STEP_DEG)
            origins.append([cx, cy, z])
            directions.append([math.cos(a), math.sin(a), 0.0])
            keys.append((li, ai, z))
    segs = _first_segments(mesh, np.array(origins), np.array(directions))
    grid = {}          # (level, angle) -> thickness, None (corner clip) or "open" (no material)
    for (li, ai, z), seg in zip(keys, segs):
        grid[(li, ai)] = (seg[0][2] if seg else "open"), z
    limit = RULES["wall_fail_below_mm"]
    samples = []
    for (li, ai), (t, z) in grid.items():
        if t is None or t == "open":
            continue
        kind = None
        if t < limit:
            # Within 10 degrees, at any height: an opening there means this is its rim
            # (beside it, or the material above or below it).
            neighbours = [grid[(lj, (ai + d) % n_ang)][0]
                          for lj in range(len(WALL_LEVELS)) for d in (-2, -1, 0, 1, 2)]
            thin_levels = sum(1 for lj in range(len(WALL_LEVELS))
                              if isinstance(grid[(lj, ai)][0], float) and grid[(lj, ai)][0] < limit)
            if thin_levels <= 1:
                kind = "one height only"
            elif "open" in neighbours:
                kind = "opening edge"
            else:
                kind = "whole wall"
        samples.append({"part": part, "thickness_mm": round(float(t), 3), "z_mm": round(float(z), 2),
                        "angle_deg": ai * WALL_STEP_DEG, "kind": kind})
    return samples


def summarise_walls(samples):
    """Split side wall samples into the whole-wall minimum and a list of local thin spots."""
    whole = [s["thickness_mm"] for s in samples if s["kind"] in (None, "whole wall")]
    local = sorted((s for s in samples if s["kind"] in ("opening edge", "one height only")),
                   key=lambda s: s["thickness_mm"])
    out = {"min_whole_wall_mm": min(whole) if whole else None,
           "min_local_wall_mm": local[0]["thickness_mm"] if local else None,
           "local_thin_spots": len(local),
           "local_thin_spots_by_kind": {k: sum(1 for s in local if s["kind"] == k)
                                        for k in ("one height only", "opening edge")},
           "wall_samples": len(samples),
           "thinnest_local_spots": local[:6]}
    return out


def manufacturability(enclosure, lid, connectors_placed, pcb_info, parts=None):
    """parts: for a split case, {"lower": model, "upper": model}. Walls and printability are
    then measured on each half; clearance and openings on the assembled case (enclosure)."""
    mesh = to_mesh(enclosure)
    box = mesh.bounds
    zmin, zmax = box[0][2], box[1][2]
    out = {}
    part_meshes = {name: to_mesh(m) for name, m in parts.items()} if parts else {"case": mesh}

    # 1. A printable part is one closed body (each half of a split case on its own).
    out["watertight"] = all(bool(m.is_watertight) for m in part_meshes.values())
    out["body_count"] = max(len(m.split(only_watertight=False)) for m in part_meshes.values())
    if parts:
        out["parts"] = {name: {"watertight": bool(m.is_watertight),
                               "body_count": len(m.split(only_watertight=False))}
                        for name, m in part_meshes.items()}

    # 2. Side wall thickness, with local thinning told apart from a thin whole wall.
    samples = []
    for name, m in part_meshes.items():
        samples += wall_samples(m, pcb_info["centre_xy"], name)
    thickness = [s["thickness_mm"] for s in samples]
    out.update(summarise_walls(samples))
    # 3. Floor thickness: vertical rays from above inside the board footprint; the lowest
    #    material segment is the floor (standoffs add to it, so the minimum is the floor).
    fx = np.linspace(pcb_info["footprint_min"][0] + 5, pcb_info["footprint_max"][0] - 5, 7)
    fy = np.linspace(pcb_info["footprint_min"][1] + 5, pcb_info["footprint_max"][1] - 5, 5)
    v_origins = np.array([[x, y, zmax + 1] for x in fx for y in fy])
    v_dirs = np.tile([0.0, 0.0, -1.0], (len(v_origins), 1))
    floor = [seg[-1][2] for seg in _first_segments(mesh, v_origins, v_dirs)
             if seg and seg[-1][2] is not None]
    walls_min = min(thickness) if thickness else None
    floor_min = min(floor) if floor else None
    overall = min([v for v in (walls_min, floor_min) if v is not None], default=None)
    out["min_side_wall_mm"] = round(walls_min, 3) if walls_min is not None else None
    out["min_floor_mm"] = round(floor_min, 3) if floor_min is not None else None
    out["min_wall_mm"] = round(overall, 3) if overall is not None else None

    # 4. Clearance between the PCB edge and the inner wall.
    #    (a) At PCB height, from the PCB edge outwards. A first hit on a face pointing the same
    #        way as the ray means the edge is already inside the wall: clearance 0.
    #    (b) 1 mm below the PCB, from 3 mm inside the edge, minus those 3 mm. This catches a wall
    #        with a slot cut for the PCB, where (a) looks straight through the slot. Rays that
    #        start inside the floor or a standoff are skipped.
    def first_hits(o, d):
        locs, idx, tri = mesh.ray.intersects_location(o, d, multiple_hits=True)
        first = {}
        for loc, r, t in zip(locs, idx, tri):
            dist = float(np.dot(loc - o[r], d[r]))
            if r not in first or dist < first[r][0]:
                first[r] = (dist, float(np.dot(mesh.face_normals[t], d[r])))
        return first
    inset = 3.0
    clearances = {}
    for side, (p0, p1, normal) in pcb_info["edges"].items():
        n = np.array([normal[0], normal[1], 0.0])
        pts = [np.array(p0) + (np.array(p1) - np.array(p0)) * t for t in np.linspace(0.1, 0.9, 9)]
        d = np.tile(n, (len(pts), 1))
        at_pcb = np.array([[p[0], p[1], pcb_info["pcb_mid_z"]] for p in pts])
        # Below the PCB the standoffs stand near the mounting holes; keep away from them.
        away = [p for p in pts if min(math.hypot(p[0] - h[0], p[1] - h[1])
                                      for h in pcb_info["holes_xy"]) > 8.0]
        below = np.array([[p[0] - n[0] * inset, p[1] - n[1] * inset, pcb_info["pcb_bottom_z"] - 1.0]
                          for p in away]).reshape(-1, 3)
        hits = [0.0 if facing > 0 else dist for dist, facing in first_hits(at_pcb, d).values()]
        if len(below):
            hits += [dist - inset for dist, facing in
                     first_hits(below, np.tile(n, (len(below), 1))).values() if facing < 0]
        clearances[side] = round(max(min(hits), 0.0), 3) if hits else None
    known = [v for v in clearances.values() if v is not None]
    out["board_to_wall_clearance_mm"] = clearances
    out["min_clearance_mm"] = min(known) if known else None

    # 5. Material left above each connector opening (thin bridges break or sag).
    bridges = []
    for c in connectors_placed:
        nx, ny = c["normal"]
        o = np.array([[c["edge_point"][0], c["edge_point"][1], zmax - 0.3]])
        seg = _first_segments(mesh, o, np.array([[nx, ny, 0.0]]))[0]
        if not seg:
            bridges.append({"connector": c["name"], "bridge_mm": None,
                            "note": "opening runs to the top edge (no bridge)"})
            continue
        mid = seg[0][0] + (seg[0][1] - seg[0][0]) / 2
        px, py = c["edge_point"][0] + nx * mid, c["edge_point"][1] + ny * mid
        vseg = _first_segments(mesh, np.array([[px, py, zmax + 1]]),
                               np.array([[0.0, 0.0, -1.0]]))[0]
        if not vseg:
            bridges.append({"connector": c["name"], "bridge_mm": None, "note": "no material"})
            continue
        top_entry = zmax + 1 - vseg[0][0]
        first_exit = zmax + 1 - vseg[0][1]
        if top_entry < c["z_top"] - 0.05:
            bridges.append({"connector": c["name"], "bridge_mm": None,
                            "note": "opening runs to the top edge (no bridge)"})
        elif first_exit <= c["z_bottom"] + 0.05:
            bridges.append({"connector": c["name"], "bridge_mm": None,
                            "note": "no opening: the wall is solid in front of this connector"})
        else:
            bridges.append({"connector": c["name"], "bridge_mm": round(top_entry - first_exit, 3)})
    out["bridges_above_openings"] = bridges

    # 6. Fits the printer.
    size = mesh.extents
    if lid is not None:
        size = np.maximum(size, to_mesh(lid).extents)
    if parts:   # each half is printed on its own
        size = np.max([m.extents for m in part_meshes.values()], axis=0)
    sorted_size = sorted(size)
    out["size_mm"] = [round(float(v), 1) for v in mesh.extents]
    out["fits_build_volume"] = all(a <= b for a, b in zip(sorted_size, sorted(RULES["build_volume_mm"])))

    # 7. Overhangs, printed as it stands (floor on the bed): downward faces off the bed.
    #    A split case: the lower half as it stands; the upper half is usually printed upside
    #    down (its top on the bed), so its downward faces are measured after flipping it.
    def overhang(m, flip=False):
        normals_z = -m.face_normals[:, 2] if flip else m.face_normals[:, 2]
        centres_z = m.triangles_center[:, 2]
        off_bed = (centres_z < m.bounds[1][2] - 0.05) if flip else (centres_z > m.bounds[0][2] + 0.05)
        limit = -math.cos(math.radians(RULES["overhang_angle_deg"]))
        return round(float(m.area_faces[(normals_z < limit) & off_bed].sum()), 1)
    if parts:
        out["overhang_area_by_part_mm2"] = {name: overhang(m, flip=(name == "upper"))
                                            for name, m in part_meshes.items()}
        out["overhang_area_mm2"] = round(sum(out["overhang_area_by_part_mm2"].values()), 1)
    else:
        out["overhang_area_mm2"] = overhang(mesh)
    return out


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------
def verify(enclosure_path, board_path, lid_path=None, board_id="raspberry_pi_4", upper_path=None):
    """upper_path: for a case split into a lower and an upper half (snap fit, lip joint),
    the upper half in the same coordinates as the lower half (enclosure_path). The board is
    then checked against the assembled case, and walls and printability on each half."""
    started = time.time()
    board_data = get_board_data(board_id)
    enclosure, source = load_model(enclosure_path)
    if upper_path and lid_path:
        raise ValueError("Give either a lid (--lid) or an upper half (--upper), not both.")
    lid, lid_source = (load_model(lid_path) if lid_path else (None, None))
    board = load_board_step(board_path)

    split = None
    parts = None
    if upper_path:
        upper, upper_source = load_model(upper_path)
        if source != "step" or upper_source != "step":
            raise ValueError("A split case needs both halves as STEP files.")
        lower = enclosure
        overlap = lower.intersect(upper)
        overlap_mm3 = round(sum(s.Volume() for s in overlap.solids().vals()), 3)
        split = {"upper_file": str(upper_path),
                 "halves_overlap_mm3": overlap_mm3,
                 "halves_collision_free": overlap_mm3 <= RULES["halves_overlap_tolerance_mm3"]}
        parts = {"lower": lower, "upper": upper}
        enclosure = lower.union(upper)   # the assembled case: placement, fit and openings

    enclosure_holes = find_vertical_holes(enclosure) if source == "step" else []
    best, tried, pcb_box, board_holes = place_board(enclosure, board, board_data, enclosure_holes)
    angle, translation, placed = best["angle"], best["translation"], best["placed"]

    connectors = find_connectors(board, pcb_box)
    fit = {"collision_volume_mm3": best["collision_mm3"],
           "collision_free": best["collision_mm3"] <= RULES["collision_tolerance_mm3"],
           "colliding_parts": colliding_parts(enclosure, placed, connectors)
           if best["collision_mm3"] > RULES["collision_tolerance_mm3"] else []}
    access = connector_access(enclosure, lid, connectors, pcb_box, angle, translation)
    mounting = mounting_check(enclosure_holes, board_holes, angle, translation, source)
    used = [m["enclosure_hole_mm"] for m in mounting.get("holes", [])
            if m["deviation_mm"] <= 1.0]
    lid_result = lid_checks(lid, lid_source, enclosure, placed, enclosure_holes, used) if lid else None

    # Board geometry after placement, for the ray measurements.
    def tp(p):
        r = _rotate_xy(p, angle)
        return (r[0] + translation[0], r[1] + translation[1])
    corners = {"x-": ((pcb_box.xmin, pcb_box.ymin), (pcb_box.xmin, pcb_box.ymax), (-1, 0)),
               "x+": ((pcb_box.xmax, pcb_box.ymin), (pcb_box.xmax, pcb_box.ymax), (1, 0)),
               "y-": ((pcb_box.xmin, pcb_box.ymin), (pcb_box.xmax, pcb_box.ymin), (0, -1)),
               "y+": ((pcb_box.xmin, pcb_box.ymax), (pcb_box.xmax, pcb_box.ymax), (0, 1))}
    edges = {s: (tp(a), tp(b), _rotate_xy(n, angle)) for s, (a, b, n) in corners.items()}
    fp = [tp((pcb_box.xmin, pcb_box.ymin)), tp((pcb_box.xmax, pcb_box.ymax))]
    pcb_info = {"centre_xy": tp(((pcb_box.xmin + pcb_box.xmax) / 2, (pcb_box.ymin + pcb_box.ymax) / 2)),
                "footprint_min": (min(p[0] for p in fp), min(p[1] for p in fp)),
                "footprint_max": (max(p[0] for p in fp), max(p[1] for p in fp)),
                "pcb_mid_z": translation[2] + (pcb_box.zmin + pcb_box.zmax) / 2,
                "pcb_bottom_z": translation[2] + pcb_box.zmin,
                "holes_xy": [tp(h) for h in board_holes],
                "edges": edges}
    placed_connectors = []
    for c in connectors:
        b = c["box"]
        mid = {"x+": (pcb_box.xmax, (b.ymin + b.ymax) / 2), "x-": (pcb_box.xmin, (b.ymin + b.ymax) / 2),
               "y+": ((b.xmin + b.xmax) / 2, pcb_box.ymax), "y-": ((b.xmin + b.xmax) / 2, pcb_box.ymin)}[c["side"]]
        normal = {"x+": (1, 0), "x-": (-1, 0), "y+": (0, 1), "y-": (0, -1)}[c["side"]]
        placed_connectors.append({"name": c["name"], "edge_point": tp(mid),
                                  "normal": _rotate_xy(normal, angle),
                                  "z_top": translation[2] + b.zmax,
                                  "z_bottom": translation[2] + b.zmin})
    make = manufacturability(enclosure, lid, placed_connectors, pcb_info, parts)
    validity = validate_cad_geometry(enclosure, expected_solids=len(enclosure.solids().vals()))

    report = {
        "enclosure_file": str(enclosure_path),
        "lid_file": str(lid_path) if lid_path else None,
        "board_file": str(board_path),
        "input_format": source,
        "placement": {"method": best["method"], "rotation_deg": angle,
                      "translation_mm": [round(v, 3) for v in translation],
                      "board_rests_on_support": best["supported"],
                      "board_inside_case": best["inside"],
                      "candidates_tried": [{"method": c["method"], "rotation_deg": c["angle"],
                                            "inside_case": c["inside"],
                                            "collision_mm3": c["collision_mm3"]} for c in tried]},
        "enclosure_geometry": validity,
        "fit": fit,
        "mounting_holes": mounting,
        "connector_access": access,
        "lid": lid_result,
        "split_case": split,
        "manufacturability": make,
        "rules": {k: list(v) if isinstance(v, tuple) else v for k, v in RULES.items()},
        "runtime_s": round(time.time() - started, 1),
    }
    report["findings"] = findings(report)
    fails = [f for f in report["findings"] if f["level"] == "fail"]
    warns = [f for f in report["findings"] if f["level"] == "warn"]
    report["verdict"] = "fail" if fails else ("pass with warnings" if warns else "pass")
    report["not_checked"] = [
        "Physical print: printer calibration, slicer settings and print orientation change real tolerances.",
        "Screw threads, screw length and tightening torque.",
        "Whether a real plug fits around the connector (only the connector face is checked).",
        "Heat, airflow, cables inside the case.",
        "Board placement assumes the case stands upright and the board lies flat on its supports.",
    ]
    if split:
        report["not_checked"].append(
            "Split case: whether the snap fit or lip actually holds and comes apart again "
            "(only the geometry of the two halves is checked, not the strength of the joint).")
    return report


def findings(r):
    """Turn measurements into pass / warn / fail lines that a person can read."""
    out = []

    def add(level, check, text):
        out.append({"level": level, "check": check, "text": text})

    g = r["enclosure_geometry"]
    if not g["all_solids_valid"] or not g["positive_volume"]:
        add("fail", "CAD geometry", "The enclosure is not a valid solid.")
    if r["placement"]["method"].startswith("centred"):
        add("warn", "Placement", "No screw-hole pattern found; the board was centred in the case.")
    if not r["placement"]["board_inside_case"]:
        add("fail", "Placement", "The board could not be placed inside the case (it would sit on a wall).")
    if not r["placement"]["board_rests_on_support"]:
        add("fail", "Placement", "Nothing under the board to rest on.")
    f = r["fit"]
    if not f["collision_free"]:
        parts = ", ".join(sorted({p["part"] for p in f["colliding_parts"]})) or "board"
        add("fail", "Collision", f"Board overlaps the enclosure by {f['collision_volume_mm3']} mm³ ({parts}).")
    m = r["mounting_holes"]
    if m["verifiable"] and not m["passed"]:
        add("fail", "Mounting holes", f"Board holes are up to {m['max_deviation_mm']} mm off the enclosure holes.")
    elif not m["verifiable"]:
        add("warn", "Mounting holes", m["note"])
    for a in r["connector_access"]:
        if not a["accessible"]:
            add("fail", "Connector access", f"{a['connector']} is blocked ({a['blocked_volume_mm3']} mm³ in the way).")
    if r["lid"]:
        l = r["lid"]
        if not l["collision_free"]:
            add("fail", "Lid", f"Lid hits the board ({l['lid_board_collision_mm3']} mm³) "
                               f"or the case ({l['lid_enclosure_collision_mm3']} mm³).")
        if l.get("fasteners_verifiable") and not l["fasteners_aligned"]:
            worst = max((p["deviation_mm"] or 99) for p in l["lid_holes"])
            add("fail", "Lid screws", f"Lid screw holes are up to {worst} mm off the case holes.")
        elif not l.get("fasteners_verifiable"):
            add("warn", "Lid screws", l["fastener_note"])
    sc = r.get("split_case")
    if sc and not sc["halves_collision_free"]:
        add("fail", "Split case", f"The lower and upper half overlap by {sc['halves_overlap_mm3']} mm³.")
    k = r["manufacturability"]
    if not k["watertight"] or k["body_count"] != 1:
        add("fail", "Printability", f"Mesh is not one closed body (watertight={k['watertight']}, bodies={k['body_count']}).")
    # Whole walls (and the floor) against the full minimum; local thinning against a lower one.
    whole = [v for v in (k.get("min_whole_wall_mm"), k.get("min_floor_mm")) if v is not None]
    w = min(whole) if whole else None
    if w is not None and w < RULES["wall_fail_below_mm"]:
        add("fail", "Wall thickness", f"Thinnest wall is {w} mm (minimum {RULES['wall_fail_below_mm']} mm).")
    elif w is not None and w < RULES["wall_warn_below_mm"]:
        add("warn", "Wall thickness", f"Thinnest wall is {w} mm (recommended {RULES['wall_warn_below_mm']} mm).")
    lw = k.get("min_local_wall_mm")
    if lw is not None and lw < RULES["local_wall_warn_below_mm"]:
        spot = k["thinnest_local_spots"][0]
        where = (f"{spot['kind']}, {spot['part']}, at {spot['angle_deg']}° from the board centre, "
                 f"z = {spot['z_mm']} mm")
        kinds = ", ".join(f"{n} {kind}" for kind, n in k["local_thin_spots_by_kind"].items() if n)
        text = (f"Wall is locally {lw} mm thin (thinnest: {where}). Thin samples below "
                f"{RULES['local_wall_warn_below_mm']} mm: {kinds}, of {k['wall_samples']}. "
                f"Whole walls are {k['min_whole_wall_mm']} mm.")
        if lw < RULES["local_wall_fail_below_mm"]:
            add("fail", "Local thinning", text + f" Below {RULES['local_wall_fail_below_mm']} mm "
                                                 "(2 extrusion lines) such a feature breaks easily.")
        else:
            add("warn", "Local thinning", text + " Check this spot on the print.")
    c = k["min_clearance_mm"]
    if c is not None and c <= 0:
        add("fail", "Clearance", "The board edge is inside the wall: the cavity is too small.")
    elif c is not None and c < RULES["clearance_fail_below_mm"]:
        add("fail", "Clearance", f"Board edge is {c} mm from the wall; a printed part will likely not fit.")
    elif c is not None and c < RULES["clearance_warn_below_mm"] - 1e-3:
        add("warn", "Clearance", f"Board edge is {c} mm from the wall (1 mm is the empirical reference).")
    for b in k["bridges_above_openings"]:
        if b.get("bridge_mm") is not None and b["bridge_mm"] < RULES["bridge_fail_below_mm"]:
            add("fail", "Thin bridge", f"Only {b['bridge_mm']} mm of material above the {b['connector']} opening.")
    if not k["fits_build_volume"]:
        add("fail", "Build volume", f"Part is {k['size_mm']} mm, larger than the printer ({list(RULES['build_volume_mm'])} mm).")
    if k["overhang_area_mm2"] > 1:
        add("warn", "Overhangs", f"{k['overhang_area_mm2']} mm² of downward-facing surface needs bridging or supports when printed upright.")
    return out


def markdown_summary(r):
    lines = [f"# Verification report: {Path(r['enclosure_file']).name}", "",
             f"**Verdict: {r['verdict']}**", "",
             f"Board placed by {r['placement']['method']}, rotated {r['placement']['rotation_deg']}°, "
             f"translation {r['placement']['translation_mm']} mm. Runtime {r['runtime_s']} s.", "",
             "| Level | Check | Finding |", "| --- | --- | --- |"]
    for f in r["findings"]:
        lines.append(f"| {f['level']} | {f['check']} | {f['text']} |")
    if not r["findings"]:
        lines.append("| pass | all | No problems found. |")
    k = r["manufacturability"]
    lines += ["", "## Measurements", "",
              f"- Collision volume: {r['fit']['collision_volume_mm3']} mm³",
              f"- Mounting holes: " + (f"max deviation {r['mounting_holes']['max_deviation_mm']} mm"
                                       if r["mounting_holes"]["verifiable"] else "not verifiable"),
              "- Connectors: " + ", ".join(f"{a['connector']} {'open' if a['accessible'] else 'BLOCKED'}"
                                           for a in r["connector_access"]),
              f"- Thinnest wall {k['min_wall_mm']} mm (side {k['min_side_wall_mm']}, floor {k['min_floor_mm']}); "
              f"whole walls {k.get('min_whole_wall_mm')} mm, local thinning {k.get('min_local_wall_mm')} mm "
              f"at {k.get('local_thin_spots', 0)} of {k.get('wall_samples', 0)} samples",
              f"- Board-to-wall clearance: {k['board_to_wall_clearance_mm']} mm",
              f"- Size {k['size_mm']} mm, overhang area {k['overhang_area_mm2']} mm²"]
    if r.get("split_case"):
        lines.append(f"- Split case: halves overlap {r['split_case']['halves_overlap_mm3']} mm³; "
                     f"overhang by part {k.get('overhang_area_by_part_mm2')} mm² (upper half measured upside down)")
    if r["lid"]:
        l = r["lid"]
        lines.append(f"- Lid: collision-free {l['collision_free']}, screw holes aligned {l.get('fasteners_aligned')}")
    lines += ["", "## Not checked", ""] + [f"- {t}" for t in r["not_checked"]]
    return "\n".join(lines) + "\n"


def _jsonable(o):
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    raise TypeError(type(o))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("enclosure", help="enclosure file (.step, .stp or .stl)")
    parser.add_argument("--board", required=True, help="Raspberry Pi 4 STEP file")
    parser.add_argument("--lid", help="optional lid file in the same coordinates as the enclosure")
    parser.add_argument("--upper", help="for a case split into two halves: the upper half (STEP) "
                                        "in the same coordinates; the enclosure is then the lower half")
    parser.add_argument("--out", default="verification_results", help="folder for the reports")
    args = parser.parse_args()

    report = verify(args.enclosure, args.board, args.lid, upper_path=args.upper)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = Path(args.enclosure).stem
    (out / f"{stem}_report.json").write_text(json.dumps(report, indent=2, default=_jsonable), encoding="utf-8")
    (out / f"{stem}_report.md").write_text(markdown_summary(report), encoding="utf-8")
    print(markdown_summary(report))


if __name__ == "__main__":
    main()
