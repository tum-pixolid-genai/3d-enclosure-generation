import argparse
import json
from pathlib import Path

import cadquery as cq


def load_shape(path):
    model = cq.importers.importStep(str(path))
    solids = model.solids().vals()

    if not solids:
        raise ValueError(f"No solids found: {path}")

    if len(solids) == 1:
        return solids[0]

    return cq.Compound.makeCompound(solids)


def make_box(xmin, xmax, ymin, ymax, zmin, zmax):
    if min(
        xmax - xmin,
        ymax - ymin,
        zmax - zmin
    ) <= 0:
        raise ValueError("Invalid box dimensions.")

    return cq.Solid.makeBox(
        xmax - xmin,
        ymax - ymin,
        zmax - zmin,
        cq.Vector(xmin, ymin, zmin)
    )


def get_pcb_bounds(hole_report):
    z_mins = []
    z_maxs = []

    for value in hole_report.values():
        if not isinstance(value, list):
            continue

        for item in value:
            if not isinstance(item, dict):
                continue

            if (
                "aligned_z_min_mm" in item
                and "aligned_z_max_mm" in item
            ):
                z_mins.append(item["aligned_z_min_mm"])
                z_maxs.append(item["aligned_z_max_mm"])

    if not z_mins or not z_maxs:
        raise ValueError(
            "Aligned PCB height could not be determined."
        )

    if (
        max(z_mins) - min(z_mins) > 0.0001
        or max(z_maxs) - min(z_maxs) > 0.0001
    ):
        raise ValueError(
            "Inconsistent PCB height information."
        )

    return min(z_mins), max(z_maxs)


def calculate_collision(shape, model):
    collisions = [
        max(0.0, shape.intersect(solid).Volume())
        for solid in model.Solids()
    ]

    return sum(collisions)


def generate_split_enclosure(
    enclosure,
    box,
    split_z,
    lid_thickness
):
    bb = box.BoundingBox()
    margin = 1.0

    if not (
        bb.zmin < split_z
        < bb.zmax - lid_thickness
    ):
        raise ValueError("Invalid split height.")

    lower_region = make_box(
        bb.xmin - margin,
        bb.xmax + margin,
        bb.ymin - margin,
        bb.ymax + margin,
        bb.zmin - margin,
        split_z
    )

    upper_region = make_box(
        bb.xmin - margin,
        bb.xmax + margin,
        bb.ymin - margin,
        bb.ymax + margin,
        split_z,
        bb.zmax + margin
    )

    lower = enclosure.intersect(
        lower_region
    ).clean()

    upper_walls = enclosure.intersect(
        upper_region
    ).clean()

    lid = make_box(
        bb.xmin,
        bb.xmax,
        bb.ymin,
        bb.ymax,
        bb.zmax - lid_thickness,
        bb.zmax
    )

    upper = upper_walls.fuse(lid).clean()

    return lower, upper, lid


def verify_split(
    enclosure,
    lower,
    upper,
    lid,
    device,
    access_paths,
    assembly_sweep,
    split_z,
    pcb_bottom,
    pcb_top,
    lid_thickness,
    tolerance=0.01
):
    lower_device_collision = calculate_collision(
        lower, device
    )

    upper_device_collision = calculate_collision(
        upper, device
    )

    lower_access_collision = calculate_collision(
        lower, access_paths
    )

    upper_access_collision = calculate_collision(
        upper, access_paths
    )

    lower_upper_collision = max(
        0.0,
        lower.intersect(upper).Volume()
    )

    lower_sweep_collision = calculate_collision(
        lower, assembly_sweep
    )

    reconstructed = lower.fuse(upper).clean()

    expected = enclosure.fuse(lid).clean()

    missing_volume = max(
        0.0,
        expected.cut(reconstructed).Volume()
    )

    unexpected_volume = max(
        0.0,
        reconstructed.cut(expected).Volume()
    )

    device_bb = device.BoundingBox()
    lid_bb = lid.BoundingBox()

    top_clearance = (
        lid_bb.zmin - device_bb.zmax
    )

    report = {
        "split_z_mm": split_z,
        "pcb_bottom_z_mm": pcb_bottom,
        "pcb_top_z_mm": pcb_top,

        "lid_thickness_mm": lid_thickness,
        "top_clearance_mm": top_clearance,

        "lower_height_mm": (
            lower.BoundingBox().zlen
        ),
        "upper_height_mm": (
            upper.BoundingBox().zlen
        ),

        "lower_volume_mm3": lower.Volume(),
        "upper_volume_mm3": upper.Volume(),

        "lower_solid_count": len(lower.Solids()),
        "upper_solid_count": len(upper.Solids()),

        "lower_geometry_valid": lower.isValid(),
        "upper_geometry_valid": upper.isValid(),

        "lower_device_collision_mm3": (
            lower_device_collision
        ),
        "upper_device_collision_mm3": (
            upper_device_collision
        ),

        "lower_access_collision_mm3": (
            lower_access_collision
        ),
        "upper_access_collision_mm3": (
            upper_access_collision
        ),

        "lower_upper_collision_mm3": (
            lower_upper_collision
        ),

        "lower_assembly_sweep_collision_mm3": (
            lower_sweep_collision
        ),

        "missing_material_mm3": missing_volume,
        "unexpected_material_mm3": unexpected_volume,

        "collision_tolerance_mm3": tolerance,

        "assembly_coordinate_system_preserved": True,
        "printing_orientation_applied": False,

        "friction_fit_generated": False,
        "closure_path_verified": False,
        "global_wall_thickness_verified": False,
        "physical_assembly_verified": False,
        "printability_verified": False
    }

    report["split_geometry_valid"] = all([
        report["lower_geometry_valid"],
        report["upper_geometry_valid"],

        report["lower_solid_count"] == 1,
        report["upper_solid_count"] == 1,

        lower.Volume() > 0,
        upper.Volume() > 0,

        top_clearance >= 0.5,

        lower_device_collision <= tolerance,
        upper_device_collision <= tolerance,

        lower_access_collision <= tolerance,
        upper_access_collision <= tolerance,

        lower_upper_collision <= tolerance,

        missing_volume <= tolerance,
        unexpected_volume <= tolerance
    ])

    return report


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--enclosure",
        default=(
            "boolean_results/"
            "enclosure_with_screw_holes.step"
        )
    )

    parser.add_argument(
        "--box",
        default="boolean_results/solid_box.step"
    )

    parser.add_argument(
        "--device",
        default="boolean_results/board_aligned.step"
    )

    parser.add_argument(
        "--holes",
        default=(
            "boolean_results/"
            "mounting_hole_report.json"
        )
    )

    parser.add_argument(
        "--access-paths",
        default=(
            "boolean_results/"
            "interface_access_paths.step"
        )
    )

    parser.add_argument(
        "--assembly-sweep",
        default=(
            "boolean_results/"
            "assembly_sweep.step"
        )
    )

    parser.add_argument(
        "--lid-thickness",
        type=float,
        default=2.0
    )

    parser.add_argument(
        "--split-offset",
        type=float,
        default=0.0
    )

    parser.add_argument(
        "--output",
        default="boolean_results"
    )

    args = parser.parse_args()

    if args.lid_thickness <= 0:
        raise ValueError(
            "Lid thickness must be positive."
        )

    print("Loading enclosure geometry...")

    enclosure = load_shape(args.enclosure)
    box = load_shape(args.box)
    device = load_shape(args.device)

    access_paths = load_shape(
        args.access_paths
    )

    assembly_sweep = load_shape(
        args.assembly_sweep
    )

    with open(args.holes, encoding="utf-8") as f:
        hole_report = json.load(f)

    pcb_bottom, pcb_top = get_pcb_bounds(
        hole_report
    )

    split_z = pcb_top + args.split_offset

    print(f"PCB bottom: {pcb_bottom:.4f} mm")
    print(f"PCB top: {pcb_top:.4f} mm")
    print(f"Split height: {split_z:.4f} mm")

    print("\nGenerating lower and upper enclosure...")

    lower, upper, lid = generate_split_enclosure(
        enclosure,
        box,
        split_z,
        args.lid_thickness
    )

    print("\nStarting split verification...")

    report = verify_split(
        enclosure,
        lower,
        upper,
        lid,
        device,
        access_paths,
        assembly_sweep,
        split_z,
        pcb_bottom,
        pcb_top,
        args.lid_thickness
    )

    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)

    report_path = output / "enclosure_split_report.json"

    report_path.write_text(
        json.dumps(report, indent=4),
        encoding="utf-8"
    )

    print("\n--- Verification ---")

    for key, value in report.items():
        print(f"{key}: {value}")

    if not report["split_geometry_valid"]:
        raise RuntimeError(
            "Enclosure split verification failed."
        )

    lower_path = output / "lower_enclosure.step"
    upper_path = output / "upper_enclosure.step"

    cq.exporters.export(
        lower,
        str(lower_path)
    )

    cq.exporters.export(
        upper,
        str(upper_path)
    )

    assembly = cq.Compound.makeCompound([
        lower,
        upper
    ])

    assembly_path = output / "split_assembly.step"

    cq.exporters.export(
        assembly,
        str(assembly_path)
    )

    print("\nEnclosure split successful.")
    print(f"Lower: {lower_path}")
    print(f"Upper: {upper_path}")
    print(f"Assembly: {assembly_path}")
    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()