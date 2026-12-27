import argparse
import json
import math
import shutil
from pathlib import Path

import cadquery as cq

from geometry.enclosure_split_model import load_shape

from geometry.printable_split_model import (
    create_print_orientation,
    verify_print_layers,
    verify_vertical_assembly
)


TOLERANCE = 0.01
EPSILON = 1e-6


def volume(shape):
    return sum(s.Volume() for s in shape.Solids())


def collision_volume(a, b):
    return volume(a.intersect(b))


def make_slot(x, y, z, length, width, depth, axis):

    angle = 0 if axis == "x" else 90

    return (
        cq.Workplane("XY")
        .workplane(offset=z)
        .center(x, y)
        .slot2D(length, width, angle)
        .extrude(depth)
        .val()
    )


def calculate_layout(
    upper,
    count,
    width,
    min_spacing,
    edge_margin
):

    bb = upper.BoundingBox()

    axis = "x" if bb.xlen >= bb.ylen else "y"

    longitudinal = (
        bb.xlen if axis == "x" else bb.ylen
    )

    transverse = (
        bb.ylen if axis == "x" else bb.xlen
    )

    available_length = longitudinal - 2 * edge_margin
    available_width = transverse - 2 * edge_margin

    if available_length < 2 * width:
        raise RuntimeError(
            "Insufficient lid length for ventilation."
        )

    maximum_count = math.floor(
        (available_width + min_spacing)
        / (width + min_spacing)
    )

    actual_count = min(count, maximum_count)

    if actual_count < 1:
        raise RuntimeError(
            "Insufficient lid width for ventilation."
        )

    length = available_length * 0.7

    if length <= width:
        raise RuntimeError(
            "Ventilation slot length is too small."
        )

    pitch = width + min_spacing

    center_x = (bb.xmin + bb.xmax) / 2
    center_y = (bb.ymin + bb.ymax) / 2

    positions = []

    for i in range(actual_count):

        offset = (
            i - (actual_count - 1) / 2
        ) * pitch

        x = (
            center_x
            if axis == "x"
            else center_x + offset
        )

        y = (
            center_y + offset
            if axis == "x"
            else center_y
        )

        positions.append({
            "slot_id": i + 1,
            "x_mm": x,
            "y_mm": y
        })

    return {
        "axis": axis,
        "requested_count": count,
        "actual_count": actual_count,
        "length_mm": length,
        "width_mm": width,
        "pitch_mm": pitch,
        "minimum_spacing_mm": min_spacing,
        "edge_margin_mm": edge_margin,
        "positions": positions
    }


def generate_ventilation(
    upper,
    lower,
    device,
    tabs,
    roots,
    access_paths,
    layout,
    lid_thickness
):

    bb = upper.BoundingBox()

    lid_bottom = bb.zmax - lid_thickness

    cut_bottom = lid_bottom - 0.1
    cut_depth = lid_thickness + 0.2

    cutters = []
    slot_reports = []

    for position in layout["positions"]:

        cutter = make_slot(
            position["x_mm"],
            position["y_mm"],
            cut_bottom,
            layout["length_mm"],
            layout["width_mm"],
            cut_depth,
            layout["axis"]
        )

        protected_collisions = {
            "tab_collision_mm3":
                collision_volume(cutter, tabs),

            "root_collision_mm3":
                collision_volume(cutter, roots),

            "device_collision_mm3":
                collision_volume(cutter, device),

            "lower_collision_mm3":
                collision_volume(cutter, lower),

            "access_collision_mm3":
                collision_volume(cutter, access_paths)
        }

        if any(
            v > TOLERANCE
            for v in protected_collisions.values()
        ):
            raise RuntimeError(
                f"Slot {position['slot_id']} "
                f"intersects protected geometry: "
                f"{protected_collisions}"
            )

        lid_probe = make_slot(
            position["x_mm"],
            position["y_mm"],
            lid_bottom,
            layout["length_mm"],
            layout["width_mm"],
            lid_thickness,
            layout["axis"]
        )

        expected_volume = volume(lid_probe)

        original_material = collision_volume(
            lid_probe,
            upper
        )

        coverage_ratio = (
            original_material / expected_volume
            if expected_volume > EPSILON
            else 0
        )

        if coverage_ratio < 0.999:
            raise RuntimeError(
                f"Slot {position['slot_id']} "
                "is not fully located in lid material."
            )

        cutters.append(cutter)

        slot_reports.append({
            **position,
            **protected_collisions,
            "original_material_coverage":
                coverage_ratio,
            "expected_removed_volume_mm3":
                expected_volume
        })

    cutter_compound = cq.Compound.makeCompound(
        cutters
    )

    modified_upper = upper.cut(
        cutter_compound
    ).clean()

    for cutter, report in zip(
        cutters,
        slot_reports
    ):

        remaining = collision_volume(
            cutter,
            modified_upper
        )

        report["remaining_material_mm3"] = remaining

        report["through_hole_valid"] = (
            remaining <= TOLERANCE
        )

        if not report["through_hole_valid"]:
            raise RuntimeError(
                f"Slot {report['slot_id']} "
                "is not completely open."
            )

    return (
        modified_upper,
        cutter_compound,
        slot_reports
    )


def verify_ventilation(
    original_upper,
    modified_upper,
    lower,
    device,
    tabs,
    roots,
    access_paths,
    lid_thickness
):

    bb = original_upper.BoundingBox()

    removed_material = original_upper.cut(
        modified_upper
    ).clean()

    added_material = modified_upper.cut(
        original_upper
    ).clean()

    protected_height = (
        bb.zlen - lid_thickness - 0.1
    )

    protected_region = (
        cq.Workplane("XY")
        .box(
            bb.xlen + 2,
            bb.ylen + 2,
            protected_height,
            centered=(True, True, False)
        )
        .translate((
            (bb.xmin + bb.xmax) / 2,
            (bb.ymin + bb.ymax) / 2,
            bb.zmin
        ))
        .val()
    )

    result = {
        "upper_geometry_valid":
            modified_upper.isValid(),

        "upper_solid_count":
            len(modified_upper.Solids()),

        "lower_geometry_valid":
            lower.isValid(),

        "lower_solid_count":
            len(lower.Solids()),

        "original_upper_volume_mm3":
            volume(original_upper),

        "modified_upper_volume_mm3":
            volume(modified_upper),

        "removed_material_mm3":
            volume(removed_material),

        "unexpected_added_material_mm3":
            volume(added_material),

        "removed_tab_material_mm3":
            collision_volume(
                removed_material, tabs
            ),

        "removed_root_material_mm3":
            collision_volume(
                removed_material, roots
            ),

        "removed_protected_lower_material_mm3":
            collision_volume(
                removed_material,
                protected_region
            ),

        "upper_device_collision_mm3":
            collision_volume(
                modified_upper, device
            ),

        "upper_lower_collision_mm3":
            collision_volume(
                modified_upper, lower
            ),

        "upper_access_collision_mm3":
            collision_volume(
                modified_upper, access_paths
            )
    }

    result["geometry_valid"] = (
        result["upper_geometry_valid"]
        and result["lower_geometry_valid"]
        and result["upper_solid_count"] == 1
        and result["lower_solid_count"] == 1
        and result["unexpected_added_material_mm3"]
            <= TOLERANCE
        and result["removed_tab_material_mm3"]
            <= TOLERANCE
        and result["removed_root_material_mm3"]
            <= TOLERANCE
        and result[
            "removed_protected_lower_material_mm3"
        ] <= TOLERANCE
        and result["upper_device_collision_mm3"]
            <= TOLERANCE
        and result["upper_lower_collision_mm3"]
            <= TOLERANCE
        and result["upper_access_collision_mm3"]
            <= TOLERANCE
    )

    return result


def main():

    parser = argparse.ArgumentParser(
        description="Automatic enclosure ventilation"
    )

    parser.add_argument("--input", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--output", required=True)

    parser.add_argument(
        "--count", type=int, default=9
    )

    parser.add_argument(
        "--width", type=float, default=2.0
    )

    parser.add_argument(
        "--min-spacing", type=float, default=2.0
    )

    parser.add_argument(
        "--edge-margin", type=float, default=3.0
    )

    parser.add_argument(
        "--inspection-step", type=float, default=0.5
    )

    parser.add_argument(
        "--print-layer-height", type=float, default=0.2
    )

    parser.add_argument(
        "--max-overhang-angle", type=float, default=45
    )

    parser.add_argument(
        "--disable", action="store_true"
    )

    args = parser.parse_args()

    if args.count < 1 and not args.disable:
        parser.error("--count must be positive.")

    if min(
        args.width,
        args.min_spacing,
        args.edge_margin,
        args.inspection_step,
        args.print_layer_height
    ) <= 0:
        parser.error("Dimensions must be positive.")

    if not 0 < args.max_overhang_angle < 90:
        parser.error(
            "Overhang angle must be between 0 and 90."
        )

    source = Path(args.input)
    base = Path(args.base)
    output = Path(args.output)

    if output.resolve() in (
        source.resolve(),
        base.resolve()
    ):
        parser.error(
            "Output must be a separate directory."
        )

    output.mkdir(
        parents=True,
        exist_ok=True
    )

    if args.disable:

        for filename in [
            "lower_enclosure.step",
            "upper_enclosure.step",
            "lower_print.step",
            "upper_print.step",
            "friction_fit_assembly.step",
            "friction_fit_tabs.step",
            "friction_fit_roots.step",
            "friction_fit_report.json"
        ]:
            shutil.copy2(
                source / filename,
                output / filename
            )

        report = {
            "ventilation_enabled": False,
            "ventilation_generated": False,
            "original_geometry_preserved": True,
            "verification_inherited_from_input": True
        }

        (output / "ventilation_report.json").write_text(
            json.dumps(report, indent=4)
        )

        print("Ventilation disabled.")
        print("Original enclosure preserved.")
        return

    print("Loading enclosure geometry...")

    upper = load_shape(
        source / "upper_enclosure.step"
    )

    lower = load_shape(
        source / "lower_enclosure.step"
    )

    tabs = load_shape(
        source / "friction_fit_tabs.step"
    )

    roots = load_shape(
        source / "friction_fit_roots.step"
    )

    device = load_shape(
        base / "board_aligned.step"
    )

    box = load_shape(
        base / "solid_box.step"
    )

    access_paths = load_shape(
        base / "interface_access_paths.step"
    )

    split_report = json.loads(
        (base / "enclosure_split_report.json")
        .read_text()
    )

    lid_thickness = float(
        split_report["lid_thickness_mm"]
    )

    if not 0 < lid_thickness < upper.BoundingBox().zlen:
        raise RuntimeError(
            "Invalid lid thickness."
        )

    print("\nCalculating ventilation layout...")

    layout = calculate_layout(
        upper,
        args.count,
        args.width,
        args.min_spacing,
        args.edge_margin
    )

    print("Slot direction:", layout["axis"])
    print("Requested slots:", args.count)
    print("Generated slots:", layout["actual_count"])
    print("Slot length:", layout["length_mm"])
    print("Slot width:", layout["width_mm"])

    print("\nGenerating ventilation slots...")

    modified_upper, cutters, slots = (
        generate_ventilation(
            upper,
            lower,
            device,
            tabs,
            roots,
            access_paths,
            layout,
            lid_thickness
        )
    )

    print("\nVerifying geometry...")

    geometry = verify_ventilation(
        upper,
        modified_upper,
        lower,
        device,
        tabs,
        roots,
        access_paths,
        lid_thickness
    )

    if not geometry["geometry_valid"]:
        raise RuntimeError(
            f"Geometry verification failed: {geometry}"
        )

    print("\nVerifying vertical assembly...")

    assembly = verify_vertical_assembly(
        lower,
        modified_upper,
        device,
        box,
        args.inspection_step
    )

    if not assembly[
        "sampled_vertical_assembly_valid"
    ]:
        raise RuntimeError(
            "Assembly verification failed."
        )

    print("\nInspecting upper print layers...")

    upper_print = create_print_orientation(
        modified_upper,
        flip=True
    )

    print_check = verify_print_layers(
        upper_print,
        args.print_layer_height,
        args.max_overhang_angle
    )

    all_slots_valid = all(
        slot["through_hole_valid"]
        for slot in slots
    )

    support_clear = print_check[
        "sampled_support_check_clear"
    ]

    total_open_area = (
        layout["actual_count"]
        * (
            (layout["length_mm"] - args.width)
            * args.width
            + math.pi * (args.width / 2) ** 2
        )
    )

    report = {
        "ventilation_enabled": True,
        "ventilation_generated": True,
        "lid_thickness_mm": lid_thickness,
        "layout": layout,
        "slots": slots,
        "total_open_area_mm2": total_open_area,
        "geometry_verification": geometry,
        "assembly_verification": assembly,
        "upper_print_verification": print_check,
        "all_slots_valid": all_slots_valid,
        "lower_enclosure_unchanged": True,
        "connection_geometry_preserved": True,
        "sampled_support_check_clear": support_clear,
        "final_geometry_valid": (
            geometry["geometry_valid"]
            and all_slots_valid
            and assembly[
                "sampled_vertical_assembly_valid"
            ]
            and support_clear
        ),
        "physical_assembly_verified": False,
        "printability_verified": False,
        "thermal_performance_verified": False
    }

    (output / "ventilation_report.json").write_text(
        json.dumps(report, indent=4)
    )

    print("\n--- Ventilation Verification ---")

    for key, value in geometry.items():
        print(f"{key}: {value}")

    print("All slots valid:", all_slots_valid)
    print("Open area mm2:", total_open_area)
    print("Assembly valid:", assembly[
        "sampled_vertical_assembly_valid"
    ])
    print("Unsupported layers:", print_check[
        "unsupported_layer_count"
    ])
    print("Sampled print support:", support_clear)
    print("Final geometry valid:",
          report["final_geometry_valid"])

    if not report["final_geometry_valid"]:
        raise RuntimeError(
            "Final verification failed. "
            "No new candidate STEP files exported."
        )

    for filename in [
        "lower_enclosure.step",
        "lower_print.step",
        "friction_fit_tabs.step",
        "friction_fit_roots.step",
        "friction_fit_report.json"
    ]:
        shutil.copy2(
            source / filename,
            output / filename
        )

    for filename, shape in [
        (
            "upper_enclosure.step",
            modified_upper
        ),
        (
            "upper_print.step",
            upper_print
        ),
        (
            "ventilation_cutters.step",
            cutters
        ),
        (
            "ventilated_assembly.step",
            cq.Compound.makeCompound([
                lower,
                modified_upper
            ])
        ),
        (
            "ventilated_assembly_with_device.step",
            cq.Compound.makeCompound([
                lower,
                modified_upper,
                device
            ])
        )
    ]:
        cq.exporters.export(
            shape,
            str(output / filename)
        )

    print("\nVentilation generation successful.")
    print("Output:", output)


if __name__ == "__main__":
    main()