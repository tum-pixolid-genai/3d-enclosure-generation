import argparse
import json
from pathlib import Path

import cadquery as cq

from geometry.mounting_hole_model import make_cylinder


def find_support_base(
    enclosure,
    x,
    y,
    pcb_bottom,
    inner_radius,
    outer_radius,
    step_mm=0.1,
    overlap_mm=0.2
):
    bounds = enclosure.BoundingBox()

    z = pcb_bottom

    while z - step_mm >= bounds.zmin:

        outer_probe = make_cylinder(
            x,
            y,
            z - step_mm,
            outer_radius,
            step_mm
        )

        inner_probe = make_cylinder(
            x,
            y,
            z - step_mm,
            inner_radius,
            step_mm
        )

        ring = outer_probe.cut(inner_probe)

        intersection = enclosure.intersect(ring)

        material_ratio = (
            intersection.Volume() / ring.Volume()
        )

        if material_ratio >= 0.95:

            base_z = max(
                z - step_mm - overlap_mm,
                bounds.zmin
            )

            return base_z

        z -= step_mm

    raise RuntimeError(
        f"No suitable support base found at "
        f"X={x}, Y={y}"
    )


def generate_standoff(
    enclosure,
    hole,
    radial_wall_mm=1.5,
    screw_clearance_mm=0.2
):
    x = hole["aligned_x_mm"]
    y = hole["aligned_y_mm"]

    pcb_bottom = hole["aligned_z_min_mm"]

    hole_radius = hole["radius_mm"]

    inner_radius = (
        hole_radius + screw_clearance_mm
    )

    outer_radius = (
        inner_radius + radial_wall_mm
    )

    base_z = find_support_base(
        enclosure,
        x,
        y,
        pcb_bottom,
        inner_radius,
        outer_radius
    )

    height = pcb_bottom - base_z

    if height <= 0:
        raise RuntimeError(
            "Invalid standoff height."
        )

    outer = make_cylinder(
        x,
        y,
        base_z,
        outer_radius,
        height
    )

    inner = make_cylinder(
        x,
        y,
        base_z,
        inner_radius,
        height
    )

    standoff = outer.cut(inner).clean()

    information = {
        "x_mm": x,
        "y_mm": y,

        "pcb_hole_diameter_mm": (
            hole["diameter_mm"]
        ),

        "inner_diameter_mm": (
            2 * inner_radius
        ),

        "outer_diameter_mm": (
            2 * outer_radius
        ),

        "base_z_mm": base_z,

        "top_z_mm": pcb_bottom,

        "height_mm": height,

        "radial_wall_mm": radial_wall_mm
    }

    return standoff, information


def calculate_collision(shape, model):

    return sum(
        shape.intersect(solid).Volume()
        for solid in model.solids().vals()
    )


def verify_standoff(
    standoff,
    enclosure,
    device,
    access_paths,
    hole,
    information,
    tolerance_mm3=0.01
):
    bounds = standoff.BoundingBox()

    center_x = (
        bounds.xmin + bounds.xmax
    ) / 2

    center_y = (
        bounds.ymin + bounds.ymax
    ) / 2

    alignment_error = (
        (
            center_x - hole["aligned_x_mm"]
        ) ** 2
        +
        (
            center_y - hole["aligned_y_mm"]
        ) ** 2
    ) ** 0.5

    height_error = abs(
        bounds.zmax
        - hole["aligned_z_min_mm"]
    )

    connection_volume = (
        enclosure.intersect(standoff).Volume()
    )

    device_collision = calculate_collision(
        standoff,
        device
    )

    access_collision = calculate_collision(
        standoff,
        access_paths
    )

    screw_probe = make_cylinder(
        information["x_mm"],
        information["y_mm"],
        information["base_z_mm"],
        information["inner_diameter_mm"] / 2,
        information["height_mm"]
    )

    screw_channel_collision = (
        standoff.intersect(screw_probe).Volume()
    )

    result = {
        "geometry_valid": standoff.isValid(),

        "single_solid": (
            len(standoff.Solids()) == 1
        ),

        "alignment_error_mm": alignment_error,

        "mounting_hole_aligned": (
            alignment_error <= 0.001
        ),

        "height_error_mm": height_error,

        "pcb_contact_height_correct": (
            height_error <= 0.001
        ),

        "connection_volume_mm3": (
            connection_volume
        ),

        "connected_to_enclosure": (
            connection_volume > tolerance_mm3
        ),

        "device_collision_mm3": (
            device_collision
        ),

        "device_collision_free": (
            device_collision <= tolerance_mm3
        ),

        "access_path_collision_mm3": (
            access_collision
        ),

        "access_paths_clear": (
            access_collision <= tolerance_mm3
        ),

        "standoff_channel_clear": (
            screw_channel_collision <= tolerance_mm3
        )
    }

    result["standoff_valid"] = all([
        result["geometry_valid"],
        result["single_solid"],
        result["mounting_hole_aligned"],
        result["pcb_contact_height_correct"],
        result["connected_to_enclosure"],
        result["device_collision_free"],
        result["access_paths_clear"],
        result["standoff_channel_clear"]
    ])

    return result


def verify_assembly_path(
    enclosure,
    device,
    step_mm=0.5,
    tolerance_mm3=0.01
):
    enclosure_bounds = enclosure.BoundingBox()

    device_bounds = device.val().BoundingBox()

    travel = max(
        0.0,
        enclosure_bounds.zmax
        - device_bounds.zmin
        + 1.0
    )

    sample_count = max(
        1,
        int(travel / step_mm) + 1
    )

    solids = device.solids().vals()

    max_collision = 0.0

    failed_positions = []

    for index in range(sample_count + 1):

        displacement = (
            travel * index / sample_count
        )

        total_collision = 0.0

        for solid in solids:

            moved = solid.translate(
                (0, 0, displacement)
            )

            b = moved.BoundingBox()

            if (
                b.zmin >= enclosure_bounds.zmax
                or b.zmax <= enclosure_bounds.zmin
                or b.xmin >= enclosure_bounds.xmax
                or b.xmax <= enclosure_bounds.xmin
                or b.ymin >= enclosure_bounds.ymax
                or b.ymax <= enclosure_bounds.ymin
            ):
                continue

            total_collision += (
                enclosure.intersect(moved).Volume()
            )

        max_collision = max(
            max_collision,
            total_collision
        )

        if total_collision > tolerance_mm3:

            failed_positions.append({
                "displacement_mm": displacement,
                "collision_mm3": total_collision
            })

        print(
            f"Assembly path: "
            f"{index + 1}/{sample_count + 1}",
            flush=True
        )

    return {
        "assembly_direction": [0, 0, 1],

        "sample_count": sample_count + 1,

        "maximum_sample_spacing_mm": (
            travel / sample_count
        ),

        "max_collision_mm3": max_collision,

        "failed_positions": failed_positions,

        "sampled_assembly_path_clear": (
            not failed_positions
        ),

        "continuous_path_verified": False
    }


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--enclosure",
        default=(
            "boolean_results/"
            "boolean_enclosure.step"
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
        "--access-paths",
        default=(
            "boolean_results/"
            "interface_access_paths.step"
        )
    )

    parser.add_argument(
        "--radial-wall",
        type=float,
        default=1.5
    )

    parser.add_argument(
        "--screw-clearance",
        type=float,
        default=0.2
    )

    parser.add_argument(
        "--output",
        default="boolean_results"
    )

    args = parser.parse_args()

    if args.radial_wall <= 0:
        raise ValueError(
            "Radial wall must be positive."
        )

    if args.screw_clearance < 0:
        raise ValueError(
            "Screw clearance cannot be negative."
        )

    enclosure = cq.importers.importStep(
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
            "No mounting hole candidates found."
        )

    output = Path(args.output)

    output.mkdir(
        parents=True,
        exist_ok=True
    )

    standoffs = []
    results = []

    for index, hole in enumerate(
        holes,
        start=1
    ):

        standoff, information = generate_standoff(
            enclosure,
            hole,
            radial_wall_mm=args.radial_wall,
            screw_clearance_mm=args.screw_clearance
        )

        verification = verify_standoff(
            standoff,
            enclosure,
            device,
            access_paths,
            hole,
            information
        )

        standoffs.append(standoff)

        results.append({
            "standoff_id": index,
            **information,
            "verification": verification
        })

        status = (
            "PASS"
            if verification["standoff_valid"]
            else "FAIL"
        )

        print(
            f"Standoff {index}: "
            f"X={information['x_mm']:.4f}, "
            f"Y={information['y_mm']:.4f}, "
            f"height={information['height_mm']:.4f} mm "
            f"| {status}"
        )

    all_standoffs_valid = all(
        item["verification"]["standoff_valid"]
        for item in results
    )

    report = {
        "mounting_hole_count": len(holes),

        "generated_standoff_count": len(
            standoffs
        ),

        "all_standoffs_valid": (
            all_standoffs_valid
        ),

        "physical_screw_fit_verified": False,

        "physical_assembly_verified": False,

        "standoffs": results
    }

    report_path = output / "standoff_report.json"

    if not all_standoffs_valid:

        report_path.write_text(
            json.dumps(report, indent=4),
            encoding="utf-8"
        )

        raise RuntimeError(
            "Standoff verification failed. "
            "Check standoff_report.json."
        )

    final_enclosure = enclosure

    for standoff in standoffs:

        final_enclosure = final_enclosure.fuse(
            standoff
        )

    final_enclosure = final_enclosure.clean()

    final_device_collision = calculate_collision(
        final_enclosure,
        device
    )

    final_access_collision = calculate_collision(
        final_enclosure,
        access_paths
    )

    added_volume = (
        final_enclosure.Volume()
        - enclosure.Volume()
    )

    assembly_report = verify_assembly_path(
        final_enclosure,
        device
    )

    report.update({
        "enclosure_geometry_valid": (
            final_enclosure.isValid()
        ),

        "enclosure_solid_count": len(
            final_enclosure.Solids()
        ),

        "added_material_volume_mm3": (
            added_volume
        ),

        "final_device_collision_mm3": (
            final_device_collision
        ),

        "final_access_collision_mm3": (
            final_access_collision
        ),

        "assembly_path_verification": (
            assembly_report
        )
    })

    report["final_geometry_valid"] = all([
        all_standoffs_valid,
        final_enclosure.isValid(),
        len(final_enclosure.Solids()) == 1,
        added_volume > 0.01,
        final_device_collision <= 0.01,
        final_access_collision <= 0.01,
        assembly_report[
            "sampled_assembly_path_clear"
        ]
    ])

    report_path.write_text(
        json.dumps(report, indent=4),
        encoding="utf-8"
    )

    print("\n--- Verification ---")

    for key, value in report.items():

        if key not in {
            "standoffs",
            "assembly_path_verification"
        }:
            print(f"{key}: {value}")

    print(
        "sampled_assembly_path_clear:",
        assembly_report[
            "sampled_assembly_path_clear"
        ]
    )

    print(
        "max_assembly_collision_mm3:",
        assembly_report["max_collision_mm3"]
    )

    if not report["final_geometry_valid"]:

        raise RuntimeError(
            "Final enclosure verification failed."
        )

    cq.exporters.export(
        cq.Compound.makeCompound(standoffs),
        str(output / "standoffs.step")
    )

    cq.exporters.export(
        final_enclosure,
        str(output / "enclosure_with_standoffs.step")
    )

    print("\nStandoff generation successful.")

    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()