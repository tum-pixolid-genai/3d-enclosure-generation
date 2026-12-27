import argparse
import json
from pathlib import Path

import cadquery as cq

from geometry.mounting_hole_model import make_cylinder


def generate_screw_hole(
    enclosure,
    hole,
    target_depth_mm=4.0,
    min_bottom_thickness_mm=2.0,
    min_depth_mm=2.0,
    diameter_ratio=0.8,
    pilot_diameter_mm=None
):
    x = hole["aligned_x_mm"]
    y = hole["aligned_y_mm"]

    top_z = hole["aligned_z_min_mm"]

    bounds = enclosure.BoundingBox()

    if pilot_diameter_mm is None:
        diameter = (
            hole["diameter_mm"] * diameter_ratio
        )
    else:
        diameter = pilot_diameter_mm

    if not 0 < diameter <= hole["diameter_mm"]:
        raise ValueError(
            "Invalid pilot hole diameter."
        )

    radius = diameter / 2

    available_depth = (
        top_z
        - bounds.zmin
        - min_bottom_thickness_mm
    )

    actual_depth = min(
        target_depth_mm,
        available_depth
    )

    if actual_depth < min_depth_mm:
        raise RuntimeError(
            f"Insufficient screw hole depth "
            f"at X={x}, Y={y}."
        )

    bottom_z = top_z - actual_depth

    cutter = make_cylinder(
        x,
        y,
        bottom_z,
        radius,
        actual_depth + 0.1
    )

    information = {
        "x_mm": x,

        "y_mm": y,

        "pcb_hole_diameter_mm": (
            hole["diameter_mm"]
        ),

        "pilot_diameter_mm": diameter,

        "target_depth_mm": target_depth_mm,

        "actual_depth_mm": actual_depth,

        "top_z_mm": top_z,

        "bottom_z_mm": bottom_z,

        "remaining_bottom_distance_mm": (
            bottom_z - bounds.zmin
        )
    }

    return cutter, information


def verify_screw_hole(
    enclosure,
    original_enclosure,
    hole,
    information,
    min_bottom_thickness_mm=2.0,
    min_radial_wall_mm=1.2,
    tolerance_mm3=0.01,
    upper_channel_radius=None,
    min_effective_depth_mm=2.0,
    inspection_step_mm=0.1
):
    x = information["x_mm"]
    y = information["y_mm"]

    radius = (
        information["pilot_diameter_mm"] / 2
    )

    depth = information["actual_depth_mm"]

    bottom_z = information["bottom_z_mm"]

    top_z = information["top_z_mm"]

    if upper_channel_radius is None:
        upper_channel_radius = radius

    if upper_channel_radius < radius:
        raise ValueError(
            "Upper channel radius cannot be "
            "smaller than pilot hole radius."
        )

    probe = make_cylinder(
        x,
        y,
        bottom_z,
        radius,
        depth
    )

    channel_collision = (
        enclosure.intersect(probe).Volume()
    )

    alignment_error = (
        (x - hole["aligned_x_mm"]) ** 2
        +
        (y - hole["aligned_y_mm"]) ** 2
    ) ** 0.5

    bottom_probe = make_cylinder(
        x,
        y,
        bottom_z - min_bottom_thickness_mm,
        radius,
        min_bottom_thickness_mm
    )

    bottom_material_ratio = (
        enclosure.intersect(bottom_probe).Volume()
        / bottom_probe.Volume()
    )

    def inspect_wall(z, height, channel_radius):

        inner = make_cylinder(
            x,
            y,
            z,
            channel_radius,
            height
        )

        outer = make_cylinder(
            x,
            y,
            z,
            channel_radius + min_radial_wall_mm,
            height
        )

        ring = outer.cut(inner)

        wall_ratio = (
            enclosure.intersect(ring).Volume()
            / ring.Volume()
        )

        local_channel_collision = (
            enclosure.intersect(inner).Volume()
        )

        return wall_ratio, local_channel_collision

    layers = []

    current_depth = 0.0

    while current_depth < depth - 1e-8:

        layer_height = min(
            inspection_step_mm,
            depth - current_depth
        )

        z = (
            top_z
            - current_depth
            - layer_height
        )

        pilot_ratio, pilot_collision = inspect_wall(
            z,
            layer_height,
            radius
        )

        upper_ratio = None

        upper_collision = None

        if (
            pilot_ratio >= 0.999
            and pilot_collision <= 0.0001
        ):

            layer_type = "pilot_hole"

            valid = True

            selected_wall_ratio = pilot_ratio

        else:

            upper_ratio, upper_collision = (
                inspect_wall(
                    z,
                    layer_height,
                    upper_channel_radius
                )
            )

            valid = (
                upper_ratio >= 0.999
                and upper_collision <= 0.0001
            )

            layer_type = (
                "upper_channel"
                if valid
                else "invalid"
            )

            selected_wall_ratio = upper_ratio

        layers.append({
            "start_depth_mm": current_depth,

            "end_depth_mm": (
                current_depth + layer_height
            ),

            "height_mm": layer_height,

            "type": layer_type,

            "pilot_wall_ratio": pilot_ratio,

            "pilot_channel_collision_mm3": (
                pilot_collision
            ),

            "upper_wall_ratio": upper_ratio,

            "upper_channel_collision_mm3": (
                upper_collision
            ),

            "selected_wall_ratio": (
                selected_wall_ratio
            ),

            "wall_valid": valid
        })

        current_depth += layer_height

    radial_material_preserved = all(
        layer["wall_valid"]
        for layer in layers
    )

    minimum_layer_wall_ratio = min(
        (
            layer["selected_wall_ratio"]
            for layer in layers
        ),
        default=0.0
    )

    effective_depth = 0.0

    for layer in reversed(layers):

        if layer["type"] != "pilot_hole":
            break

        effective_depth += layer["height_mm"]

    upper_channel_depth = 0.0

    for layer in layers:

        if layer["type"] != "upper_channel":
            break

        upper_channel_depth += layer["height_mm"]

    profile_valid = (
        abs(
            upper_channel_depth
            + effective_depth
            - depth
        ) <= 0.0001
    )

    removed_material = (
        original_enclosure.intersect(probe).Volume()
    )

    result = {
        "alignment_error_mm": alignment_error,

        "screw_hole_aligned": (
            alignment_error <= 0.001
        ),

        "channel_collision_mm3": (
            channel_collision
        ),

        "screw_channel_clear": (
            channel_collision <= tolerance_mm3
        ),

        "bottom_material_ratio": (
            bottom_material_ratio
        ),

        "bottom_material_preserved": (
            bottom_material_ratio >= 0.999
        ),

        "minimum_layer_wall_ratio": (
            minimum_layer_wall_ratio
        ),

        "radial_material_preserved": (
            radial_material_preserved
        ),

        "upper_channel_diameter_mm": (
            upper_channel_radius * 2
        ),

        "upper_channel_depth_mm": (
            upper_channel_depth
        ),

        "effective_pilot_depth_mm": (
            effective_depth
        ),

        "minimum_effective_depth_mm": (
            min_effective_depth_mm
        ),

        "effective_depth_sufficient": (
            effective_depth + 1e-8
            >= min_effective_depth_mm
        ),

        "channel_profile_valid": profile_valid,

        "removed_material_mm3": removed_material,

        "material_removed": (
            removed_material > tolerance_mm3
        ),

        "inspection_step_mm": inspection_step_mm,

        "inspected_layer_count": len(layers),

        "inspected_layers": layers
    }

    result["screw_hole_valid"] = all([
        result["screw_hole_aligned"],
        result["screw_channel_clear"],
        result["bottom_material_preserved"],
        result["radial_material_preserved"],
        result["effective_depth_sufficient"],
        result["channel_profile_valid"],
        result["material_removed"]
    ])

    return result


def calculate_collision(shape, model):

    return sum(
        shape.intersect(solid).Volume()
        for solid in model.solids().vals()
    )


def find_matching_standoff(
    standoff_data,
    x,
    y,
    tolerance_mm=0.001
):
    matches = [
        item
        for item in standoff_data
        if abs(item["x_mm"] - x) <= tolerance_mm
        and abs(item["y_mm"] - y) <= tolerance_mm
    ]

    if len(matches) != 1:
        raise RuntimeError(
            f"Expected exactly one matching standoff "
            f"at X={x}, Y={y}, "
            f"but found {len(matches)}."
        )

    return matches[0]


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--enclosure",
        default=(
            "boolean_results/"
            "enclosure_with_standoffs.step"
        )
    )

    parser.add_argument(
        "--device",
        default=(
            "boolean_results/"
            "board_aligned.step"
        )
    )

    parser.add_argument(
        "--holes",
        default=(
            "boolean_results/"
            "mounting_hole_report.json"
        )
    )

    parser.add_argument(
        "--standoff-report",
        default=None
    )

    parser.add_argument(
        "--access-paths",
        default=(
            "boolean_results/"
            "interface_access_paths.step"
        )
    )

    parser.add_argument(
        "--depth",
        type=float,
        default=4.0
    )

    parser.add_argument(
        "--min-bottom-thickness",
        type=float,
        default=2.0
    )

    parser.add_argument(
        "--min-depth",
        type=float,
        default=2.0
    )

    parser.add_argument(
        "--min-radial-wall",
        type=float,
        default=1.2
    )

    parser.add_argument(
        "--diameter-ratio",
        type=float,
        default=0.8
    )

    parser.add_argument(
        "--pilot-diameter",
        type=float,
        default=None
    )

    parser.add_argument(
        "--inspection-step",
        type=float,
        default=0.1
    )

    parser.add_argument(
        "--output",
        default="boolean_results"
    )

    args = parser.parse_args()

    if not 0 < args.diameter_ratio <= 1:
        raise ValueError(
            "Invalid diameter ratio."
        )

    if min(
        args.depth,
        args.min_depth,
        args.min_bottom_thickness,
        args.min_radial_wall,
        args.inspection_step
    ) <= 0:
        raise ValueError(
            "Dimensions must be positive."
        )

    if args.depth < args.min_depth:
        raise ValueError(
            "Target depth is below minimum depth."
        )

    original_enclosure = cq.importers.importStep(
        args.enclosure
    ).val()

    device = cq.importers.importStep(
        args.device
    )

    access_paths = cq.importers.importStep(
        args.access_paths
    )

    hole_report = json.loads(
        Path(args.holes).read_text(
            encoding="utf-8"
        )
    )

    holes = hole_report["mounting_holes"]

    if not holes:
        raise RuntimeError(
            "No mounting holes found."
        )

    if args.standoff_report is None:

        standoff_report_path = (
            Path(args.enclosure).parent
            / "standoff_report.json"
        )

    else:

        standoff_report_path = Path(
            args.standoff_report
        )

    standoff_report = json.loads(
        standoff_report_path.read_text(
            encoding="utf-8"
        )
    )

    if not standoff_report.get(
        "final_geometry_valid", False
    ):
        raise RuntimeError(
            "The input standoff geometry "
            "has not passed verification."
        )

    standoff_data = standoff_report["standoffs"]

    if len(standoff_data) != len(holes):
        raise RuntimeError(
            "Mounting hole count does not match "
            "standoff count."
        )

    cutters = []

    information_list = []

    for hole in holes:

        cutter, information = generate_screw_hole(
            original_enclosure,
            hole,
            target_depth_mm=args.depth,
            min_bottom_thickness_mm=(
                args.min_bottom_thickness
            ),
            min_depth_mm=args.min_depth,
            diameter_ratio=args.diameter_ratio,
            pilot_diameter_mm=args.pilot_diameter
        )

        matching_standoff = find_matching_standoff(
            standoff_data,
            information["x_mm"],
            information["y_mm"]
        )

        if abs(
            matching_standoff["top_z_mm"]
            - information["top_z_mm"]
        ) > 0.001:
            raise RuntimeError(
                "Standoff top height does not match "
                "the mounting hole position."
            )

        information["upper_channel_radius_mm"] = (
            matching_standoff["inner_diameter_mm"] / 2
        )

        cutters.append(cutter)

        information_list.append(information)

    final_enclosure = original_enclosure

    print("Starting screw hole Boolean Cut...")

    for index, cutter in enumerate(
        cutters,
        start=1
    ):

        final_enclosure = final_enclosure.cut(
            cutter
        )

        print(
            f"Screw hole Boolean Cut: "
            f"{index}/{len(cutters)}",
            flush=True
        )

    final_enclosure = final_enclosure.clean()

    results = []

    print("\nStarting screw hole verification...")

    for index, (hole, information) in enumerate(
        zip(holes, information_list),
        start=1
    ):

        verification = verify_screw_hole(
            final_enclosure,
            original_enclosure,
            hole,
            information,
            min_bottom_thickness_mm=(
                args.min_bottom_thickness
            ),
            min_radial_wall_mm=(
                args.min_radial_wall
            ),
            upper_channel_radius=(
                information["upper_channel_radius_mm"]
            ),
            min_effective_depth_mm=args.min_depth,
            inspection_step_mm=args.inspection_step
        )

        results.append({
            "screw_hole_id": index,

            **information,

            "verification": verification
        })

        status = (
            "PASS"
            if verification["screw_hole_valid"]
            else "FAIL"
        )

        print(
            f"Screw hole {index}: "
            f"X={information['x_mm']:.4f}, "
            f"Y={information['y_mm']:.4f}, "
            f"diameter="
            f"{information['pilot_diameter_mm']:.4f} mm, "
            f"depth="
            f"{information['actual_depth_mm']:.4f} mm "
            f"| {status}"
        )

        print(
            f"  Upper channel depth: "
            f"{verification['upper_channel_depth_mm']:.4f} mm"
        )

        print(
            f"  Effective pilot depth: "
            f"{verification['effective_pilot_depth_mm']:.4f} mm"
        )

        print(
            f"  Minimum layer wall ratio: "
            f"{verification['minimum_layer_wall_ratio']:.6f}"
        )

        print(
            f"  Bottom material ratio: "
            f"{verification['bottom_material_ratio']:.6f}"
        )

    device_collision = calculate_collision(
        final_enclosure,
        device
    )

    access_collision = calculate_collision(
        final_enclosure,
        access_paths
    )

    removed_volume = (
        original_enclosure.Volume()
        - final_enclosure.Volume()
    )

    all_holes_valid = all(
        item["verification"]["screw_hole_valid"]
        for item in results
    )

    all_radial_walls_valid = all(
        item["verification"]["radial_material_preserved"]
        for item in results
    )

    all_bottom_material_valid = all(
        item["verification"]["bottom_material_preserved"]
        for item in results
    )

    all_effective_depths_valid = all(
        item["verification"]["effective_depth_sufficient"]
        for item in results
    )

    all_channel_profiles_valid = all(
        item["verification"]["channel_profile_valid"]
        for item in results
    )

    report = {
        "source_enclosure": args.enclosure,

        "source_mounting_hole_report": args.holes,

        "source_standoff_report": str(
            standoff_report_path
        ),

        "generated_screw_hole_count": len(results),

        "all_screw_holes_valid": all_holes_valid,

        "all_radial_walls_valid": (
            all_radial_walls_valid
        ),

        "all_bottom_material_valid": (
            all_bottom_material_valid
        ),

        "all_effective_depths_valid": (
            all_effective_depths_valid
        ),

        "all_channel_profiles_valid": (
            all_channel_profiles_valid
        ),

        "minimum_bottom_thickness_mm": (
            args.min_bottom_thickness
        ),

        "minimum_radial_wall_mm": (
            args.min_radial_wall
        ),

        "minimum_effective_depth_mm": (
            args.min_depth
        ),

        "inspection_step_mm": (
            args.inspection_step
        ),

        "removed_material_volume_mm3": (
            removed_volume
        ),

        "enclosure_geometry_valid": (
            final_enclosure.isValid()
        ),

        "enclosure_solid_count": len(
            final_enclosure.Solids()
        ),

        "device_collision_mm3": device_collision,

        "access_path_collision_mm3": access_collision,

        "physical_screw_fit_verified": False,

        "thread_strength_verified": False,

        "global_wall_thickness_verified": False,

        "screw_holes": results
    }

    report["final_geometry_valid"] = all([
        all_holes_valid,
        all_radial_walls_valid,
        all_bottom_material_valid,
        all_effective_depths_valid,
        all_channel_profiles_valid,
        final_enclosure.isValid(),
        len(final_enclosure.Solids()) == 1,
        removed_volume > 0.01,
        device_collision <= 0.01,
        access_collision <= 0.01
    ])

    output = Path(args.output)

    output.mkdir(
        parents=True,
        exist_ok=True
    )

    report_path = output / "screw_hole_report.json"

    report_path.write_text(
        json.dumps(report, indent=4),
        encoding="utf-8"
    )

    print("\n--- Verification ---")

    for key, value in report.items():

        if key != "screw_holes":
            print(f"{key}: {value}")

    if not report["final_geometry_valid"]:

        raise RuntimeError(
            "Screw hole verification failed. "
            "Check screw_hole_report.json."
        )

    enclosure_path = (
        output / "enclosure_with_screw_holes.step"
    )

    cutter_path = (
        output / "screw_hole_cutters.step"
    )

    cq.exporters.export(
        final_enclosure,
        str(enclosure_path)
    )

    cq.exporters.export(
        cq.Compound.makeCompound(cutters),
        str(cutter_path)
    )

    print("\nScrew hole generation successful.")

    print(f"Enclosure: {enclosure_path}")

    print(f"Cutters: {cutter_path}")

    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()