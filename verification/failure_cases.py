"""Build a correct reference case, deliberately broken variants and two "external" cases,
then run the verifier on all of them and write a results table.

Usage (from the repository root):
    python -m verification.failure_cases --board raspberry-pi-4.step

Writes the test models to verification/cases/ and the reports and tables to
verification/results/. Each broken case changes exactly one thing in the reference case,
so the table shows whether the verifier catches that one defect.
"""

import argparse
import csv
import json
import os
import shutil
from pathlib import Path

import cadquery as cq

from geometry.assembly_verification import (
    align_board_to_enclosure,
    get_assembly_configuration,
    load_board_step,
    suggest_port_cutouts,
)
from geometry.cad_model import add_lid_fasteners, create_enclosure, create_screw_lid
from verification.verify_enclosure import _jsonable, markdown_summary, verify

HERE = Path(__file__).resolve().parent
CASES = HERE / "cases"
RESULTS = HERE / "results"


def make_dims(inner_w, inner_l, inner_h, wall):
    # Same convention as geometry/checks.py: open top, floor = wall thickness.
    return {"inner_width_mm": inner_w, "inner_length_mm": inner_l, "inner_height_mm": inner_h,
            "outer_width_mm": inner_w + 2 * wall, "outer_length_mm": inner_l + 2 * wall,
            "outer_height_mm": inner_h + wall}


def cut_openings(enclosure, cutouts, dims, wall, open_thin_bridges=True):
    """Like apply_port_cutouts in geometry/, but the open-to-top fix can be switched off
    (to build the thin-bridge failure case) and openings that cross the top are cut anyway."""
    top = dims["outer_height_mm"] / 2
    for c in cutouts:
        z_max = c["z_max"]
        if open_thin_bridges and 0 < top - z_max < 1.2:
            z_max = top + 1.0
        if c["z_max"] > top:
            z_max = top + 1.0
        u_mid, u_size = (c["u_min"] + c["u_max"]) / 2, c["u_max"] - c["u_min"]
        z_mid, z_size = (c["z_min"] + z_max) / 2, z_max - c["z_min"]
        if c["face"] in ("x+", "x-"):
            sign = 1 if c["face"] == "x+" else -1
            x = sign * (dims["outer_width_mm"] / 2 - wall / 2)
            tool = cq.Workplane("XY").box(wall + 2, u_size, z_size).translate((x, u_mid, z_mid))
        else:
            sign = 1 if c["face"] == "y+" else -1
            y = sign * (dims["outer_length_mm"] / 2 - wall / 2)
            tool = cq.Workplane("XY").box(u_size, wall + 2, z_size).translate((u_mid, y, z_mid))
        enclosure = enclosure.cut(tool)
    return enclosure


def build_case(board, dims, wall, mounting, *, detect_reach_mm=0.6, openings=True,
               open_thin_bridges=True, lid_config=None, standoff_mm=3.0, opening_dims=None):
    """Generated-style case. detect_reach_mm > 0 also opens connectors that stop just at the
    inner wall (the pipeline's version uses 0 and misses the two micro-HDMI ports)."""
    enclosure = create_enclosure(dims, wall_thickness_mm=wall, mounting=mounting)
    # opening_dims: plan the openings for another cavity size (used for the too-small case,
    # where the openings are placed as for the correct size and only the cavity shrinks).
    plan = opening_dims or dims
    aligned = align_board_to_enclosure(board, plan, wall, standoff_mm,
                                       pcb_origin_x=42.5, pcb_origin_y=28.0)
    if openings:
        cutouts = suggest_port_cutouts(aligned, plan, wall + detect_reach_mm, 0.5)
        enclosure = cut_openings(enclosure, cutouts, dims, wall, open_thin_bridges)
    enclosure = add_lid_fasteners(enclosure, dims)
    lid = create_screw_lid(dims, lid_config)
    return enclosure, lid


def build_independent_case(board_step_path):
    """A case modelled from scratch, without the pipeline's code, to stand in for an
    enclosure made with another tool: corner at the origin, 2.5 mm walls, 4 mm standoffs with
    2.6 mm holes, 3 mm extra room on one side, openings cut around every connector face.
    It is then rotated 90 degrees and moved, as a third-party file would be."""
    board = cq.importers.importStep(str(board_step_path))
    wall, floor, standoff, top = 2.5, 2.5, 4.0, 21.0
    x0, x1, y0, y1 = -1.5, 86.5, -1.5, 59.5          # cavity around the PCB (0..85, 0..56)
    outer = (cq.Workplane("XY").box(x1 - x0 + 2 * wall, y1 - y0 + 2 * wall, top + standoff + floor)
             .translate(((x0 + x1) / 2, (y0 + y1) / 2, (top - standoff - floor) / 2)))
    cavity = (cq.Workplane("XY").box(x1 - x0, y1 - y0, top + standoff + 1)
              .translate(((x0 + x1) / 2, (y0 + y1) / 2, (top - standoff + 1) / 2)))
    case = outer.cut(cavity)
    for hx, hy in [(3.5, 3.5), (3.5, 52.5), (61.5, 3.5), (61.5, 52.5)]:
        post = cq.Workplane("XY").circle(3.0).extrude(standoff).translate((hx, hy, -standoff))
        case = case.union(post)
        hole = cq.Workplane("XY").circle(1.3).extrude(standoff + 1).translate((hx, hy, -standoff - 0.5))
        case = case.cut(hole)
    margin = 1.0
    for solid in board.solids().vals():
        b = solid.BoundingBox()
        if b.zlen < 2.5:
            continue
        if b.xmax > 85.3 and b.ylen >= 3:        # x+ side: USB, Ethernet
            tool = (cq.Workplane("XY").box(wall + 4, b.ylen + 2 * margin, b.zlen + 2 * margin)
                    .translate((x1 + wall / 2, (b.ymin + b.ymax) / 2, (b.zmin + b.zmax) / 2)))
            case = case.cut(tool)
        if b.ymin < -0.3 and b.xlen >= 3:        # y- side: USB-C, HDMI, audio
            tool = (cq.Workplane("XY").box(b.xlen + 2 * margin, wall + 4, b.zlen + 2 * margin)
                    .translate(((b.xmin + b.xmax) / 2, y0 - wall / 2, (b.zmin + b.zmax) / 2)))
            case = case.cut(tool)
    return case.rotate((0, 0, 0), (0, 0, 1), 90).translate((120, 35, 10))


def export(model, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    cq.exporters.export(model, str(path))
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--board", required=True, help="Raspberry Pi 4 STEP file")
    parser.add_argument("--pipeline-case", help="optional: an enclosure STEP made by the current "
                        "pipeline (enclosure_candidate_cutouts.step), with --pipeline-lid")
    parser.add_argument("--pipeline-lid")
    args = parser.parse_args()

    board = load_board_step(args.board)
    data, dims, mounting = get_assembly_configuration()
    wall = 2.0

    cases = []  # (id, title, defect, expected verdict, expected failing check, enclosure, lid)

    good, good_lid = build_case(board, dims, wall, mounting)
    cases.append(("G0", "Reference case", "none: every connector opened, lid with 4 screws",
                  "pass", None, export(good, CASES / "G0_reference/enclosure.step"),
                  export(good_lid, CASES / "G0_reference/lid.step")))

    if args.pipeline_case:
        folder = CASES / "P0_pipeline_output"
        folder.mkdir(parents=True, exist_ok=True)
        enc = Path(shutil.copy(args.pipeline_case, folder / "enclosure.step"))
        lid = Path(shutil.copy(args.pipeline_lid, folder / "lid.step")) if args.pipeline_lid else None
        cases.append(("P0", "Current pipeline output", "openings only where the board hits the wall",
                      "unknown", None, enc, lid))

    variants = [
        ("F1", "No openings", "no connector openings at all", "Connector access",
         dict(openings=False)),
        ("F2", "Cavity too small", "inner cavity 3 mm shorter and narrower than the board needs",
         "Collision", dict(dims=make_dims(84.0, 55.0, 21.6, wall), opening_dims=dims)),
        ("F3", "Standoffs shifted", "two standoffs 2 mm off the Pi 4 hole pattern", "Mounting holes",
         dict(mounting={**mounting, "spacing_x_mm": mounting["spacing_x_mm"] + 2.0})),
        ("F4", "Walls too thin", "0.6 mm walls and floor", "Wall thickness",
         dict(dims=make_dims(87.0, 58.0, 21.6, 0.6), wall=0.6)),
        ("F5", "Thin bridge", "USB openings stop 0.5 mm below the top edge", "Thin bridge",
         dict(open_thin_bridges=False)),
        ("F6", "Lid holes off", "lid screw holes 1.5 mm off the case holes", "Lid screws",
         dict(lid_config={"side_offset_mm": 0.5})),
        ("F7", "No standoffs", "board lies on the floor; pins under the PCB hit it", "Collision",
         dict(mounting=None)),
        ("F8", "Case too low", "2 mm lower: USB and Ethernet hit the lid", "Lid",
         dict(dims=make_dims(87.0, 58.0, 19.6, wall))),
    ]
    for cid, title, defect, check, change in variants:
        d = change.get("dims", dims)
        w = change.get("wall", wall)
        m = change["mounting"] if "mounting" in change else mounting
        enc, lid = build_case(board, d, w, m,
                              openings=change.get("openings", True),
                              open_thin_bridges=change.get("open_thin_bridges", True),
                              lid_config=change.get("lid_config"),
                              opening_dims=change.get("opening_dims"))
        folder = CASES / f"{cid}_{title.lower().replace(' ', '_')}"
        cases.append((cid, title, defect, "fail", check,
                      export(enc, folder / "enclosure.step"), export(lid, folder / "lid.step")))

    # External models: the verifier gets no information about how they were made.
    cases.append(("E1", "Reference case as STL", "same as G0, but mesh files (no hole geometry)",
                  "pass", None, export(good, CASES / "E1_reference_stl/enclosure.stl"),
                  export(good_lid, CASES / "E1_reference_stl/lid.stl")))
    independent = build_independent_case(args.board)
    cases.append(("E2", "Independently modelled case", "other code, other coordinates, rotated 90°, "
                  "2.5 mm walls, 4 mm standoffs, no lid", "pass", None,
                  export(independent, CASES / "E2_independent/enclosure.step"), None))
    cases.append(("E3", "Independent case as STL", "E2 as a mesh: the board can only be centred",
                  "unknown", None, export(independent, CASES / "E3_independent_stl/enclosure.stl"), None))

    RESULTS.mkdir(parents=True, exist_ok=True)
    rows = []
    for cid, title, defect, expected, check, enc, lid in cases:
        print(f"{cid} {title} ...", flush=True)
        rel = lambda p: os.path.relpath(p) if p else None  # readable paths in the reports
        report = verify(rel(enc), args.board, rel(lid))
        stem = f"{cid}_{title.lower().replace(' ', '_')}"
        (RESULTS / f"{stem}_report.json").write_text(
            json.dumps(report, indent=2, default=_jsonable), encoding="utf-8")
        (RESULTS / f"{stem}_report.md").write_text(markdown_summary(report), encoding="utf-8")
        failed = sorted({f["check"] for f in report["findings"] if f["level"] == "fail"})
        if expected == "pass":
            correct = report["verdict"] in ("pass", "pass with warnings")
        elif expected == "fail":
            correct = report["verdict"] == "fail" and check in failed
        else:
            correct = None
        rows.append({"id": cid, "case": title, "injected defect": defect,
                     "expected": expected + (f" ({check})" if check else ""),
                     "verdict": report["verdict"], "failed checks": "; ".join(failed) or "-",
                     "as expected": {True: "yes", False: "NO", None: "n/a"}[correct],
                     "placement": f"{report['placement']['method']}, {report['placement']['rotation_deg']}°",
                     "runtime s": report["runtime_s"]})
        print(f"   -> {report['verdict']} | {rows[-1]['failed checks']}", flush=True)

    with open(RESULTS / "failure_cases.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    cols = list(rows[0])
    md = ["# Verification test cases", "",
          "| " + " | ".join(cols) + " |", "| " + " | ".join("---" for _ in cols) + " |"]
    md += ["| " + " | ".join(str(r[c]) for c in cols) + " |" for r in rows]
    (RESULTS / "failure_cases.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
