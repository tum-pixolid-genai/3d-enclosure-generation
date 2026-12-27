import argparse
import json
import math
from pathlib import Path

import cadquery as cq

from OCP.BRepAdaptor import BRepAdaptor_Surface

from geometry.step_metadata_model import read_named_components
from geometry.interface_sweep_model import find_pcb


def make_cylinder(x, y, z, radius, height):
    return cq.Solid.makeCylinder(
        radius,
        height,
        cq.Vector(x, y, z),
        cq.Vector(0, 0, 1)
    )


def detect_through_holes(pcb, tolerance=0.0001):
    bounds = pcb.BoundingBox()
    thickness = bounds.zlen

    candidates = {}

    for face in pcb.Faces():

        if face.geomType() != "CYLINDER":
            continue

        surface = BRepAdaptor_Surface(face.wrapped)
        cylinder = surface.Cylinder()

        center = cylinder.Location()
        axis = cylinder.Axis().Direction()
        radius = cylinder.Radius()

        if abs(abs(axis.Z()) - 1.0) > tolerance:
            continue

        x = center.X()
        y = center.Y()

        key = (
            round(x, 5),
            round(y, 5),
            round(radius, 5)
        )

        if key not in candidates:
            candidates[key] = {
                "x": x,
                "y": y,
                "radius": radius,
                "surface_area": 0.0,
                "z_min": float("inf"),
                "z_max": float("-inf")
            }

        face_bounds = face.BoundingBox()
        candidate = candidates[key]

        candidate["surface_area"] += face.Area()

        candidate["z_min"] = min(
            candidate["z_min"],
            face_bounds.zmin
        )

        candidate["z_max"] = max(
            candidate["z_max"],
            face_bounds.zmax
        )

    holes = []
    rejected = []

    for candidate in candidates.values():

        x = candidate["x"]
        y = candidate["y"]
        radius = candidate["radius"]

        full_height = (
            abs(candidate["z_min"] - bounds.zmin)
            <= tolerance
            and
            abs(candidate["z_max"] - bounds.zmax)
            <= tolerance
        )

        expected_area = (
            2 * math.pi * radius * thickness
        )

        circumference_ratio = (
            candidate["surface_area"]
            / expected_area
        )

        full_circumference = (
            abs(circumference_ratio - 1.0)
            <= 0.01
        )

        result = {
            "x_mm": x,
            "y_mm": y,
            "diameter_mm": 2 * radius,
            "radius_mm": radius,
            "z_min_mm": bounds.zmin,
            "z_max_mm": bounds.zmax,
            "through_full_thickness": full_height,
            "full_circumference": full_circumference,
            "circumference_ratio": circumference_ratio
        }

        if not full_height:
            result["reason"] = "not_through_hole"
            rejected.append(result)
            continue

        if not full_circumference:
            result["reason"] = "incomplete_cylinder"
            rejected.append(result)
            continue

        probe_radius = radius * 0.95

        hole_probe = make_cylinder(
            x,
            y,
            bounds.zmin,
            probe_radius,
            thickness
        )

        internal_collision = pcb.intersect(
            hole_probe
        ).Volume()

        outer_radius = radius + 0.1

        outer_probe = make_cylinder(
            x,
            y,
            bounds.zmin,
            outer_radius,
            thickness
        )

        inner_probe = make_cylinder(
            x,
            y,
            bounds.zmin,
            radius,
            thickness
        )

        surrounding_ring = outer_probe.cut(
            inner_probe
        )

        surrounding_material = pcb.intersect(
            surrounding_ring
        ).Volume()

        surrounding_ratio = (
            surrounding_material
            / surrounding_ring.Volume()
        )

        result["internal_collision_mm3"] = (
            internal_collision
        )

        result["surrounding_material_ratio"] = (
            surrounding_ratio
        )

        if internal_collision > 0.001:
            result["reason"] = "not_empty_inside"
            rejected.append(result)
            continue

        if surrounding_ratio < 0.95:
            result["reason"] = "insufficient_surrounding_material"
            rejected.append(result)
            continue

        holes.append(result)

    return holes, rejected


def classify_mounting_holes(
    holes,
    min_diameter_mm=2.0
):
    mounting_candidates = []
    other_holes = []

    for hole in holes:

        if hole["diameter_mm"] >= min_diameter_mm:
            mounting_candidates.append(hole)

        else:
            other_holes.append(hole)

    return mounting_candidates, other_holes


def align_holes(holes, translation):

    dx, dy, dz = translation

    aligned = []

    for hole in holes:

        aligned.append({
            **hole,

            "aligned_x_mm": hole["x_mm"] + dx,

            "aligned_y_mm": hole["y_mm"] + dy,

            "aligned_z_min_mm": hole["z_min_mm"] + dz,

            "aligned_z_max_mm": hole["z_max_mm"] + dz
        })

    return aligned


def export_hole_markers(holes, output_path):

    markers = []

    for hole in holes:

        height = (
            hole["aligned_z_max_mm"]
            - hole["aligned_z_min_mm"]
        )

        marker = make_cylinder(
            hole["aligned_x_mm"],
            hole["aligned_y_mm"],
            hole["aligned_z_min_mm"],
            hole["radius_mm"],
            height
        )

        markers.append(marker)

    if markers:

        compound = cq.Compound.makeCompound(
            markers
        )

        cq.exporters.export(
            compound,
            str(output_path)
        )


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "device_step",
        nargs="?",
        default="raspberry-pi-4.step"
    )

    parser.add_argument(
        "--aligned-device",
        default="boolean_results/board_aligned.step"
    )

    parser.add_argument(
        "--min-diameter",
        type=float,
        default=2.0
    )

    parser.add_argument(
        "--output",
        default="boolean_results"
    )

    args = parser.parse_args()

    if args.min_diameter <= 0:
        raise ValueError(
            "Minimum diameter must be positive."
        )

    components = read_named_components(
        args.device_step
    )

    pcb = find_pcb(components)

    original = cq.importers.importStep(
        args.device_step
    )

    aligned_device = cq.importers.importStep(
        args.aligned_device
    )

    original_bounds = original.val().BoundingBox()

    aligned_bounds = (
        aligned_device.val().BoundingBox()
    )

    translation = (
        aligned_bounds.xmin - original_bounds.xmin,
        aligned_bounds.ymin - original_bounds.ymin,
        aligned_bounds.zmin - original_bounds.zmin
    )

    translated_bounds = original.val().translate(
        translation
    ).BoundingBox()

    if not all(
        abs(
            getattr(translated_bounds, key)
            - getattr(aligned_bounds, key)
        ) <= 0.00001
        for key in [
            "xmin", "xmax",
            "ymin", "ymax",
            "zmin", "zmax"
        ]
    ):
        raise RuntimeError(
            "Aligned device does not match translation."
        )

    holes, rejected = detect_through_holes(pcb)

    mounting_candidates, other_holes = (
        classify_mounting_holes(
            holes,
            min_diameter_mm=args.min_diameter
        )
    )

    aligned_holes = align_holes(
        mounting_candidates,
        translation
    )

    aligned_holes.sort(
        key=lambda hole: (
            hole["aligned_x_mm"],
            hole["aligned_y_mm"]
        )
    )

    print("\n--- Mounting Hole Candidates ---")

    for index, hole in enumerate(
        aligned_holes,
        start=1
    ):

        print(
            f"Hole {index}: "
            f"X={hole['aligned_x_mm']:.4f}, "
            f"Y={hole['aligned_y_mm']:.4f}, "
            f"diameter={hole['diameter_mm']:.4f} mm"
        )

    report = {
        "source_file": args.device_step,

        "translation_mm": list(translation),

        "pcb_thickness_mm": (
            pcb.BoundingBox().zlen
        ),

        "minimum_mounting_diameter_mm": (
            args.min_diameter
        ),

        "detected_through_hole_count": len(holes),

        "mounting_hole_candidate_count": len(
            aligned_holes
        ),

        "other_through_hole_count": len(
            other_holes
        ),

        "rejected_cylindrical_feature_count": len(
            rejected
        ),

        "mounting_hole_purpose_verified": False,

        "mounting_holes": aligned_holes,

        "other_through_holes": other_holes,

        "rejected_features": rejected
    }

    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)

    report_path = output / "mounting_hole_report.json"

    report_path.write_text(
        json.dumps(report, indent=4),
        encoding="utf-8"
    )

    export_hole_markers(
        aligned_holes,
        output / "mounting_hole_markers.step"
    )

    print("\n--- Verification ---")

    for key, value in report.items():

        if key not in {
            "mounting_holes",
            "other_through_holes",
            "rejected_features"
        }:

            print(f"{key}: {value}")

    print(f"\nReport exported to: {report_path}")


if __name__ == "__main__":
    main()