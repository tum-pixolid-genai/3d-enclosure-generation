import argparse
import json
from pathlib import Path

import cadquery as cq


def generate_assembly_sweep(
    box,
    device,
    clearance_mm=0.5,
    exit_margin_mm=1.0
):
    if clearance_mm < 0:
        raise ValueError("Clearance cannot be negative.")

    if exit_margin_mm <= 0:
        raise ValueError("Exit margin must be positive.")

    box_bounds = box.val().BoundingBox()
    device_bounds = device.val().BoundingBox()

    sweep_distance = (
        box_bounds.zmax
        - device_bounds.zmin
        + exit_margin_mm
    )

    if sweep_distance <= 0:
        raise ValueError("Invalid sweep distance.")

    device_solids = device.solids().vals()

    if not device_solids:
        raise ValueError("No device solids found.")

    sweep_solids = []

    for solid in device_solids:
        bounds = solid.BoundingBox()

        x_min = bounds.xmin - clearance_mm
        x_max = bounds.xmax + clearance_mm

        y_min = bounds.ymin - clearance_mm
        y_max = bounds.ymax + clearance_mm

        z_min = bounds.zmin - clearance_mm
        z_max = (
            bounds.zmax
            + sweep_distance
            + clearance_mm
        )

        x_length = x_max - x_min
        y_length = y_max - y_min
        z_length = z_max - z_min

        sweep_solid = cq.Solid.makeBox(
            x_length,
            y_length,
            z_length,
            cq.Vector(x_min, y_min, z_min)
        )

        sweep_solids.append(sweep_solid)

    sweep = cq.Compound.makeCompound(sweep_solids)

    report = {
        "sweep_method": "component_bounding_box",
        "sweep_direction": [0, 0, 1],
        "sweep_distance_mm": sweep_distance,
        "clearance_mm": clearance_mm,
        "exit_margin_mm": exit_margin_mm,
        "device_solid_count": len(device_solids),
        "sweep_solid_count": len(sweep_solids),
        "device_final_lowest_z": (
            device_bounds.zmin + sweep_distance
        ),
        "box_highest_z": box_bounds.zmax,
        "device_fully_exits_box": (
            device_bounds.zmin + sweep_distance
            > box_bounds.zmax
        ),
        "all_sweep_solids_valid": all(
            solid.isValid()
            for solid in sweep_solids
        ),
        "exact_geometry_sweep": False
    }

    return sweep, report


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
        "--clearance",
        type=float,
        default=0.5
    )

    parser.add_argument(
        "--exit-margin",
        type=float,
        default=1.0
    )

    parser.add_argument(
        "--output",
        default="boolean_results"
    )

    args = parser.parse_args()

    box = cq.importers.importStep(args.box)
    device = cq.importers.importStep(args.device)

    sweep, report = generate_assembly_sweep(
        box,
        device,
        args.clearance,
        args.exit_margin
    )

    print(json.dumps(report, indent=4))

    if not (
        report["device_fully_exits_box"]
        and report["all_sweep_solids_valid"]
        and report["device_solid_count"]
        == report["sweep_solid_count"]
    ):
        raise RuntimeError(
            "Assembly sweep verification failed."
        )

    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)

    step_file = output / "assembly_sweep.step"
    report_file = output / "assembly_sweep_report.json"

    cq.exporters.export(sweep, str(step_file))

    report_file.write_text(
        json.dumps(report, indent=4),
        encoding="utf-8"
    )

    print(f"\nSTEP exported to: {step_file}")
    print(f"Report exported to: {report_file}")


if __name__ == "__main__":
    main()