import argparse
import json
from pathlib import Path

import cadquery as cq


def calculate_sliding_lid_allowance(
    x_mm,
    y_mm,
    z_mm,
    slide_axis="x",
    rail_depth=2.0,
    min_wall=2.0,
    lid_thickness=2.0,
    upper_rail_thickness=2.0,
    lower_rail_thickness=2.0,
    horizontal_gap=0.2,
    vertical_gap=0.2
):
    if min(
        x_mm,
        y_mm,
        z_mm,
        rail_depth,
        min_wall,
        lid_thickness,
        upper_rail_thickness,
        lower_rail_thickness
    ) <= 0:
        raise ValueError(
            "All dimensions must be positive."
        )

    if min(horizontal_gap, vertical_gap) < 0:
        raise ValueError(
            "Clearances must not be negative."
        )

    if slide_axis not in ("x", "y"):
        raise ValueError(
            "Sliding axis must be x or y."
        )

    side_allowance = (
        rail_depth
        + min_wall
        + horizontal_gap
    )

    top_allowance = (
        lower_rail_thickness
        + lid_thickness
        + 2 * vertical_gap
        + upper_rail_thickness
    )

    final_x = x_mm
    final_y = y_mm
    final_z = z_mm + top_allowance

    if slide_axis == "x":
        final_y += 2 * side_allowance
    else:
        final_x += 2 * side_allowance

    report = {
        "connection_mode": "sliding_lid",
        "slide_axis": slide_axis,

        "base_x_mm": x_mm,
        "base_y_mm": y_mm,
        "base_z_mm": z_mm,

        "final_x_mm": final_x,
        "final_y_mm": final_y,
        "final_z_mm": final_z,

        "rail_depth_mm": rail_depth,
        "min_wall_mm": min_wall,
        "lid_thickness_mm": lid_thickness,

        "upper_rail_thickness_mm": (
            upper_rail_thickness
        ),

        "lower_rail_thickness_mm": (
            lower_rail_thickness
        ),

        "horizontal_gap_mm": horizontal_gap,
        "vertical_gap_mm": vertical_gap,

        "side_allowance_per_side_mm": (
            side_allowance
        ),

        "top_allowance_mm": top_allowance,

        "rail_region_reserved": True,
        "rails_generated": False,
        "sliding_path_verified": False
    }

    return final_x, final_y, final_z, report


def generate_solid_box(x_mm, y_mm, z_mm):
    if min(x_mm, y_mm, z_mm) <= 0:
        raise ValueError(
            "All dimensions must be positive."
        )

    box = cq.Workplane("XY").box(
        x_mm,
        y_mm,
        z_mm,
        centered=(True, True, True)
    )

    return box


def verify_solid_box(box, x_mm, y_mm, z_mm):
    shape = box.val()
    bounds = shape.BoundingBox()

    tolerance = 0.000001

    dimensions_valid = (
        abs(bounds.xlen - x_mm) < tolerance
        and abs(bounds.ylen - y_mm) < tolerance
        and abs(bounds.zlen - z_mm) < tolerance
    )

    volume_valid = (
        abs(shape.Volume() - x_mm * y_mm * z_mm)
        < tolerance
    )

    report = {
        "x_mm": bounds.xlen,
        "y_mm": bounds.ylen,
        "z_mm": bounds.zlen,

        "x_min": bounds.xmin,
        "x_max": bounds.xmax,
        "y_min": bounds.ymin,
        "y_max": bounds.ymax,
        "z_min": bounds.zmin,
        "z_max": bounds.zmax,

        "volume_mm3": shape.Volume(),
        "solid_count": box.solids().size(),

        "dimensions_valid": dimensions_valid,
        "volume_valid": volume_valid,
        "geometry_valid": shape.isValid()
    }

    return report


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--x", type=float, required=True)
    parser.add_argument("--y", type=float, required=True)
    parser.add_argument("--z", type=float, required=True)

    parser.add_argument(
        "--connection",
        choices=("standard", "sliding_lid"),
        default="standard"
    )

    parser.add_argument(
        "--slide-axis",
        choices=("x", "y"),
        default="x"
    )

    parser.add_argument(
        "--rail-depth",
        type=float,
        default=2.0
    )

    parser.add_argument(
        "--min-wall",
        type=float,
        default=2.0
    )

    parser.add_argument(
        "--lid-thickness",
        type=float,
        default=2.0
    )

    parser.add_argument(
        "--upper-rail-thickness",
        type=float,
        default=2.0
    )

    parser.add_argument(
        "--lower-rail-thickness",
        type=float,
        default=2.0
    )

    parser.add_argument(
        "--horizontal-gap",
        type=float,
        default=0.2
    )

    parser.add_argument(
        "--vertical-gap",
        type=float,
        default=0.2
    )

    parser.add_argument(
        "--output",
        default="boolean_results"
    )

    args = parser.parse_args()

    x_mm = args.x
    y_mm = args.y
    z_mm = args.z

    allowance_report = {
        "connection_mode": "standard"
    }

    if args.connection == "sliding_lid":

        (
            x_mm,
            y_mm,
            z_mm,
            allowance_report
        ) = calculate_sliding_lid_allowance(
            args.x,
            args.y,
            args.z,
            args.slide_axis,
            args.rail_depth,
            args.min_wall,
            args.lid_thickness,
            args.upper_rail_thickness,
            args.lower_rail_thickness,
            args.horizontal_gap,
            args.vertical_gap
        )

    box = generate_solid_box(
        x_mm,
        y_mm,
        z_mm
    )

    report = verify_solid_box(
        box,
        x_mm,
        y_mm,
        z_mm
    )

    report.update(allowance_report)

    for key, value in report.items():
        print(f"{key}: {value}")

    if not (
        report["dimensions_valid"]
        and report["volume_valid"]
        and report["geometry_valid"]
        and report["solid_count"] == 1
    ):
        raise RuntimeError(
            "Solid box verification failed."
        )

    output = Path(args.output)
    output.mkdir(
        parents=True,
        exist_ok=True
    )

    step_file = output / "solid_box.step"

    cq.exporters.export(
        box,
        str(step_file)
    )

    report_file = output / "solid_box_report.json"

    report_file.write_text(
        json.dumps(report, indent=4),
        encoding="utf-8"
    )

    print(f"\nSTEP exported to: {step_file}")
    print(f"Report exported to: {report_file}")


if __name__ == "__main__":
    main()