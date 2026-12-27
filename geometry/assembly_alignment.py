import argparse
import json
from pathlib import Path

import cadquery as cq


def get_bounds(model):
    bounds = model.val().BoundingBox()

    return {
        "x_min": bounds.xmin,
        "x_max": bounds.xmax,
        "y_min": bounds.ymin,
        "y_max": bounds.ymax,
        "z_min": bounds.zmin,
        "z_max": bounds.zmax,
        "x_length": bounds.xlen,
        "y_length": bounds.ylen,
        "z_length": bounds.zlen
    }


def align_device(box, device, bottom_clearance_mm=3.0):
    if bottom_clearance_mm < 0:
        raise ValueError("Bottom clearance cannot be negative.")

    box_bounds = get_bounds(box)
    device_bounds = get_bounds(device)

    box_center_x = (
        box_bounds["x_min"] + box_bounds["x_max"]
    ) / 2

    box_center_y = (
        box_bounds["y_min"] + box_bounds["y_max"]
    ) / 2

    device_center_x = (
        device_bounds["x_min"] + device_bounds["x_max"]
    ) / 2

    device_center_y = (
        device_bounds["y_min"] + device_bounds["y_max"]
    ) / 2

    dx = box_center_x - device_center_x
    dy = box_center_y - device_center_y

    dz = (
        box_bounds["z_min"]
        + bottom_clearance_mm
        - device_bounds["z_min"]
    )

    aligned_device = device.translate((dx, dy, dz))

    return aligned_device, (dx, dy, dz)


def verify_alignment(box, original_device, aligned_device):
    box_bounds = get_bounds(box)
    original_bounds = get_bounds(original_device)
    aligned_bounds = get_bounds(aligned_device)

    tolerance = 0.000001

    clearances = {
        "x_negative": (
            aligned_bounds["x_min"] - box_bounds["x_min"]
        ),
        "x_positive": (
            box_bounds["x_max"] - aligned_bounds["x_max"]
        ),
        "y_negative": (
            aligned_bounds["y_min"] - box_bounds["y_min"]
        ),
        "y_positive": (
            box_bounds["y_max"] - aligned_bounds["y_max"]
        ),
        "z_negative": (
            aligned_bounds["z_min"] - box_bounds["z_min"]
        ),
        "z_positive": (
            box_bounds["z_max"] - aligned_bounds["z_max"]
        )
    }

    inside_box = all(
        value >= -tolerance
        for value in clearances.values()
    )

    dimensions_preserved = all(
        abs(original_bounds[key] - aligned_bounds[key])
        < tolerance
        for key in ["x_length", "y_length", "z_length"]
    )

    original_count = original_device.solids().size()
    aligned_count = aligned_device.solids().size()

    report = {
        "original_device_bounds": original_bounds,
        "aligned_device_bounds": aligned_bounds,
        "box_bounds": box_bounds,
        "clearances_mm": clearances,
        "original_solid_count": original_count,
        "aligned_solid_count": aligned_count,
        "solid_count_preserved": (
            original_count == aligned_count
        ),
        "dimensions_preserved": dimensions_preserved,
        "inside_box": inside_box,
        "geometry_valid": aligned_device.val().isValid()
    }

    return report


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("device_step")

    parser.add_argument(
        "--box",
        default="boolean_results/solid_box.step"
    )

    parser.add_argument(
        "--bottom-clearance",
        type=float,
        default=3.0
    )

    parser.add_argument(
        "--output",
        default="boolean_results"
    )

    args = parser.parse_args()

    box = cq.importers.importStep(args.box)
    device = cq.importers.importStep(args.device_step)

    aligned_device, translation = align_device(
        box,
        device,
        args.bottom_clearance
    )

    report = verify_alignment(
        box,
        device,
        aligned_device
    )

    report["translation_mm"] = {
        "x": translation[0],
        "y": translation[1],
        "z": translation[2]
    }

    print(json.dumps(report, indent=4))

    if not (
        report["inside_box"]
        and report["dimensions_preserved"]
        and report["solid_count_preserved"]
        and report["geometry_valid"]
    ):
        raise RuntimeError("Device alignment verification failed.")

    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)

    step_file = output / "board_aligned.step"
    report_file = output / "alignment_report.json"

    cq.exporters.export(aligned_device, str(step_file))

    report_file.write_text(
        json.dumps(report, indent=4),
        encoding="utf-8"
    )

    print(f"\nSTEP exported to: {step_file}")
    print(f"Report exported to: {report_file}")


if __name__ == "__main__":
    main()