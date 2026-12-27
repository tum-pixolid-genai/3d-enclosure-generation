import argparse
import json
from pathlib import Path

import cadquery as cq


def apply_boolean_cut(enclosure, cutters, label):
    solids = cutters.solids().vals()

    if not solids:
        raise ValueError(f"No cutters found: {label}")

    total = len(solids)

    for index, cutter in enumerate(solids, start=1):
        enclosure = enclosure.cut(cutter)

        if index % 20 == 0 or index == total:
            print(
                f"{label}: {index}/{total}",
                flush=True
            )

    return enclosure.clean()


def generate_boolean_enclosure(
    box,
    assembly_sweep,
    interface_sweep
):
    enclosure = box.val()

    enclosure = apply_boolean_cut(
        enclosure,
        assembly_sweep,
        "Assembly Boolean Cut"
    )

    intermediate_volume = enclosure.Volume()

    enclosure = apply_boolean_cut(
        enclosure,
        interface_sweep,
        "Interface Boolean Cut"
    )

    return enclosure, intermediate_volume


def calculate_collisions(enclosure, model):
    collisions = [
        enclosure.intersect(solid).Volume()
        for solid in model.solids().vals()
    ]

    return {
        "total_collision_mm3": sum(collisions),
        "max_collision_mm3": max(
            collisions,
            default=0.0
        )
    }


def verify_enclosure(
    box,
    enclosure,
    device,
    assembly_sweep,
    interface_sweep,
    access_paths,
    intermediate_volume,
    tolerance_mm3=0.01
):
    original_volume = box.val().Volume()
    remaining_volume = enclosure.Volume()

    device_collision = calculate_collisions(
        enclosure,
        device
    )

    assembly_collision = calculate_collisions(
        enclosure,
        assembly_sweep
    )

    interface_collision = calculate_collisions(
        enclosure,
        interface_sweep
    )

    access_collision = calculate_collisions(
        enclosure,
        access_paths
    )

    report = {
        "original_box_volume_mm3": original_volume,

        "volume_after_assembly_cut_mm3": (
            intermediate_volume
        ),

        "remaining_volume_mm3": remaining_volume,

        "assembly_removed_volume_mm3": (
            original_volume - intermediate_volume
        ),

        "interface_removed_volume_mm3": (
            intermediate_volume - remaining_volume
        ),

        "total_removed_volume_mm3": (
            original_volume - remaining_volume
        ),

        "removed_percentage": (
            (original_volume - remaining_volume)
            / original_volume * 100
        ),

        "enclosure_solid_count": len(
            enclosure.Solids()
        ),

        "geometry_valid": enclosure.isValid(),

        "device_collision_mm3": (
            device_collision["total_collision_mm3"]
        ),

        "device_collision_free": (
            device_collision["total_collision_mm3"]
            <= tolerance_mm3
        ),

        "max_assembly_sweep_collision_mm3": (
            assembly_collision["max_collision_mm3"]
        ),

        "assembly_sweep_clear": (
            assembly_collision["max_collision_mm3"]
            <= tolerance_mm3
        ),

        "max_interface_sweep_collision_mm3": (
            interface_collision["max_collision_mm3"]
        ),

        "interface_sweep_clear": (
            interface_collision["max_collision_mm3"]
            <= tolerance_mm3
        ),

        "max_access_path_collision_mm3": (
            access_collision["max_collision_mm3"]
        ),

        "enclosure_access_paths_clear": (
            access_collision["max_collision_mm3"]
            <= tolerance_mm3
        ),

        "collision_tolerance_mm3": tolerance_mm3,

        "physical_assembly_verified": False,

        "actual_plug_fit_verified": False,

        "printability_verified": False
    }

    report["boolean_geometry_valid"] = all([
        report["geometry_valid"],
        report["enclosure_solid_count"] == 1,
        report["device_collision_free"],
        report["assembly_sweep_clear"],
        report["interface_sweep_clear"],
        report["enclosure_access_paths_clear"],
        0 < remaining_volume < original_volume
    ])

    return report


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--box",
        default="boolean_results/solid_box.step"
    )

    parser.add_argument(
        "--device",
        default="boolean_results/board_aligned.step"
    )

    parser.add_argument(
        "--assembly-sweep",
        default="boolean_results/assembly_sweep.step"
    )

    parser.add_argument(
        "--interface-sweep",
        default="boolean_results/interface_sweep.step"
    )

    parser.add_argument(
        "--access-paths",
        default=(
            "boolean_results/interface_access_paths.step"
        )
    )

    parser.add_argument(
        "--output",
        default="boolean_results"
    )

    args = parser.parse_args()

    box = cq.importers.importStep(args.box)

    device = cq.importers.importStep(args.device)

    assembly_sweep = cq.importers.importStep(
        args.assembly_sweep
    )

    interface_sweep = cq.importers.importStep(
        args.interface_sweep
    )

    access_paths = cq.importers.importStep(
        args.access_paths
    )

    print("Starting Boolean enclosure generation...\n")

    enclosure, intermediate_volume = (
        generate_boolean_enclosure(
            box,
            assembly_sweep,
            interface_sweep
        )
    )

    print("\nStarting geometry verification...")

    report = verify_enclosure(
        box,
        enclosure,
        device,
        assembly_sweep,
        interface_sweep,
        access_paths,
        intermediate_volume
    )

    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)

    report_path = output / "boolean_cut_report.json"

    report_path.write_text(
        json.dumps(report, indent=4),
        encoding="utf-8"
    )

    print("\n--- Verification ---")

    for key, value in report.items():
        print(f"{key}: {value}")

    if not report["boolean_geometry_valid"]:
        raise RuntimeError(
            "Boolean enclosure verification failed."
        )

    step_path = output / "boolean_enclosure.step"

    cq.exporters.export(
        enclosure,
        str(step_path)
    )

    print("\nBoolean enclosure exported successfully.")
    print(f"STEP: {step_path}")
    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()