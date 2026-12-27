import argparse
import json
import math
from pathlib import Path

import cadquery as cq

from geometry.enclosure_split_model import (
    load_shape,
    make_box,
    get_pcb_bounds,
    calculate_collision
)


TOLERANCE = 0.01
EPSILON = 0.00001
MARGIN = 1.0


def volume(shape):
    return sum(
        solid.Volume()
        for solid in shape.Solids()
    )


def bounds(shape):
    bb = shape.BoundingBox()

    return {
        "xmin": bb.xmin,
        "xmax": bb.xmax,
        "ymin": bb.ymin,
        "ymax": bb.ymax,
        "zmin": bb.zmin,
        "zmax": bb.zmax
    }


def identify_interface_regions(
    access_paths,
    box,
    split_margin
):
    bb = box.BoundingBox()
    regions = []

    for index, solid in enumerate(
        access_paths.Solids()
    ):
        b = solid.BoundingBox()

        directions = []

        if b.xmin < bb.xmin - EPSILON:
            directions.append("x-")

        if b.xmax > bb.xmax + EPSILON:
            directions.append("x+")

        if b.ymin < bb.ymin - EPSILON:
            directions.append("y-")

        if b.ymax > bb.ymax + EPSILON:
            directions.append("y+")

        if len(directions) != 1:
            raise RuntimeError(
                f"Interface {index + 1}: "
                f"ambiguous access direction "
                f"{directions}"
            )

        z_min = b.zmin + split_margin
        z_max = b.zmax - split_margin

        if z_min >= z_max:
            raise RuntimeError(
                f"Interface {index + 1}: "
                "insufficient opening height."
            )

        regions.append({
            "interface_id": index + 1,
            "direction": directions[0],

            "xmin": max(
                bb.xmin,
                b.xmin
            ),

            "xmax": min(
                bb.xmax,
                b.xmax
            ),

            "ymin": max(
                bb.ymin,
                b.ymin
            ),

            "ymax": min(
                bb.ymax,
                b.ymax
            ),

            "opening_zmin": b.zmin,
            "opening_zmax": b.zmax,

            "allowed_split_min": z_min,
            "allowed_split_max": z_max
        })

    if not regions:
        raise RuntimeError(
            "No side interface regions found."
        )

    return regions


def select_split_height(
    preferred_z,
    minimum_z,
    maximum_z
):
    return min(
        max(preferred_z, minimum_z),
        maximum_z
    )


def calculate_split_layout(
    regions,
    box,
    pcb_top,
    protected_z,
    lid_thickness,
    transition_margin
):
    bb = box.BoundingBox()

    minimum_z = max(
        bb.zmin + lid_thickness,
        protected_z
    )

    maximum_z = (
        bb.zmax - lid_thickness
    )

    if minimum_z >= maximum_z:
        raise RuntimeError(
            "No usable split height."
        )

    common_min = max(
        [minimum_z] + [
            r["allowed_split_min"]
            for r in regions
        ]
    )

    common_max = min(
        [maximum_z] + [
            r["allowed_split_max"]
            for r in regions
        ]
    )

    if common_min <= common_max:
        split_z = select_split_height(
            pcb_top,
            common_min,
            common_max
        )

        for region in regions:
            region["split_z"] = split_z

        return {
            "mode": "horizontal",
            "base_split_z": split_z,
            "regions": regions
        }

    base_split_z = select_split_height(
        pcb_top,
        minimum_z,
        maximum_z
    )

    for region in regions:

        local_min = max(
            minimum_z,
            region["allowed_split_min"]
        )

        local_max = min(
            maximum_z,
            region["allowed_split_max"]
        )

        if local_min > local_max:
            raise RuntimeError(
                f"Interface "
                f"{region['interface_id']}: "
                "split would enter protected "
                "lower geometry."
            )

        region["split_z"] = (
            select_split_height(
                base_split_z,
                local_min,
                local_max
            )
        )

        region["xmin"] = max(
            bb.xmin - MARGIN,
            region["xmin"]
            - transition_margin
        )

        region["xmax"] = min(
            bb.xmax + MARGIN,
            region["xmax"]
            + transition_margin
        )

        region["ymin"] = max(
            bb.ymin - MARGIN,
            region["ymin"]
            - transition_margin
        )

        region["ymax"] = min(
            bb.ymax + MARGIN,
            region["ymax"]
            + transition_margin
        )

    return {
        "mode": "stepped",
        "base_split_z": base_split_z,
        "regions": regions
    }


def intervals_overlap(
    a_min,
    a_max,
    b_min,
    b_max
):
    return (
        min(a_max, b_max)
        - max(a_min, b_min)
        > EPSILON
    )


def regions_overlap(a, b):

    return (
        intervals_overlap(
            a["xmin"],
            a["xmax"],
            b["xmin"],
            b["xmax"]
        )

        and intervals_overlap(
            a["ymin"],
            a["ymax"],
            b["ymin"],
            b["ymax"]
        )
    )


def resolve_overlapping_regions(layout):

    regions = layout["regions"]

    if layout["mode"] == "horizontal":
        return layout

    groups = []

    for region in regions:

        matching = []

        for group in groups:

            if any(
                regions_overlap(region, other)
                for other in group
            ):
                matching.append(group)

        if not matching:
            groups.append([region])
            continue

        merged = [region]

        for group in matching:
            merged.extend(group)
            groups.remove(group)

        groups.append(merged)

    for group in groups:

        minimum_z = max(
            r["allowed_split_min"]
            for r in group
        )

        maximum_z = min(
            r["allowed_split_max"]
            for r in group
        )

        if minimum_z > maximum_z:
            ids = [
                r["interface_id"]
                for r in group
            ]

            raise RuntimeError(
                f"Overlapping interface regions "
                f"{ids} have incompatible "
                "split heights."
            )

        shared_z = select_split_height(
            layout["base_split_z"],
            minimum_z,
            maximum_z
        )

        for region in group:
            region["split_z"] = shared_z

    return layout


def generate_split(
    enclosure,
    box,
    layout,
    lid_thickness
):
    bb = box.BoundingBox()

    base_z = layout["base_split_z"]

    lower_region = make_box(
        bb.xmin - MARGIN,
        bb.xmax + MARGIN,
        bb.ymin - MARGIN,
        bb.ymax + MARGIN,
        bb.zmin - MARGIN,
        base_z
    )

    if layout["mode"] == "stepped":

        for region in layout["regions"]:

            local_z = region["split_z"]

            if abs(
                local_z - base_z
            ) <= EPSILON:
                continue

            adjustment = make_box(
                region["xmin"],
                region["xmax"],
                region["ymin"],
                region["ymax"],
                min(base_z, local_z),
                max(base_z, local_z)
            )

            if local_z > base_z:

                lower_region = (
                    lower_region.fuse(
                        adjustment
                    ).clean()
                )

            else:

                lower_region = (
                    lower_region.cut(
                        adjustment
                    ).clean()
                )

    lid = make_box(
        bb.xmin,
        bb.xmax,
        bb.ymin,
        bb.ymax,
        bb.zmax - lid_thickness,
        bb.zmax
    )

    complete_enclosure = (
        enclosure.fuse(lid).clean()
    )

    lower = complete_enclosure.intersect(
        lower_region
    ).clean()

    upper = complete_enclosure.cut(
        lower_region
    ).clean()

    return (
        lower,
        upper,
        complete_enclosure,
        lower_region
    )


def verify_interface_splits(
    layout,
    lower_region,
    access_paths,
    box
):
    results = []

    bb = box.BoundingBox()

    solids = access_paths.Solids()

    for region in layout["regions"]:

        index = region["interface_id"] - 1

        access = solids[index]

        split_z = region["split_z"]

        lower_part = volume(
            access.intersect(
                lower_region
            )
        )

        upper_part = volume(
            access.cut(
                lower_region
            )
        )

        height_valid = (
            region["allowed_split_min"]
            - EPSILON

            <= split_z

            <= region["allowed_split_max"]
            + EPSILON
        )

        direction = region["direction"]

        b = access.BoundingBox()

        probe_depth = 0.1

        if direction == "x-":

            probe = make_box(
                bb.xmin,
                bb.xmin + probe_depth,
                b.ymin,
                b.ymax,
                b.zmin,
                b.zmax
            )

        elif direction == "x+":

            probe = make_box(
                bb.xmax - probe_depth,
                bb.xmax,
                b.ymin,
                b.ymax,
                b.zmin,
                b.zmax
            )

        elif direction == "y-":

            probe = make_box(
                b.xmin,
                b.xmax,
                bb.ymin,
                bb.ymin + probe_depth,
                b.zmin,
                b.zmax
            )

        else:

            probe = make_box(
                b.xmin,
                b.xmax,
                bb.ymax - probe_depth,
                bb.ymax,
                b.zmin,
                b.zmax
            )

        lower_probe = volume(
            probe.intersect(
                lower_region
            )
        )

        upper_probe = volume(
            probe.cut(
                lower_region
            )
        )

        valid = all([
            height_valid,
            lower_part > EPSILON,
            upper_part > EPSILON,
            lower_probe > EPSILON,
            upper_probe > EPSILON
        ])

        results.append({
            "interface_id": (
                region["interface_id"]
            ),

            "direction": direction,

            "opening_zmin_mm": (
                region["opening_zmin"]
            ),

            "opening_zmax_mm": (
                region["opening_zmax"]
            ),

            "split_z_mm": split_z,

            "lower_access_volume_mm3": (
                lower_part
            ),

            "upper_access_volume_mm3": (
                upper_part
            ),

            "lower_wall_probe_mm3": (
                lower_probe
            ),

            "upper_wall_probe_mm3": (
                upper_probe
            ),

            "interface_split_valid": valid
        })

        print(
            f"Interface "
            f"{region['interface_id']} "
            f"({direction}): "
            f"split Z={split_z:.4f} mm | "
            f"{'PASS' if valid else 'FAIL'}",
            flush=True
        )

    return results


def verify_vertical_assembly(
    lower,
    upper,
    device,
    box,
    step_mm
):
    bb = box.BoundingBox()

    travel = bb.zlen + MARGIN

    sample_count = max(
        1,
        math.ceil(travel / step_mm)
    )

    max_lower_device_collision = 0.0

    max_upper_device_collision = 0.0

    max_upper_lower_collision = 0.0

    failed_samples = []

    for index in range(
        sample_count + 1
    ):
        distance = (
            travel * index / sample_count
        )

        moved_device = device.translate(
            (0, 0, distance)
        )

        moved_upper = upper.translate(
            (0, 0, distance)
        )

        lower_device_collision = (
            calculate_collision(
                lower,
                moved_device
            )
        )

        upper_device_collision = (
            calculate_collision(
                moved_upper,
                device
            )
        )

        upper_lower_collision = volume(
            moved_upper.intersect(lower)
        )

        max_lower_device_collision = max(
            max_lower_device_collision,
            lower_device_collision
        )

        max_upper_device_collision = max(
            max_upper_device_collision,
            upper_device_collision
        )

        max_upper_lower_collision = max(
            max_upper_lower_collision,
            upper_lower_collision
        )

        if max(
            lower_device_collision,
            upper_device_collision,
            upper_lower_collision
        ) > TOLERANCE:

            failed_samples.append({
                "distance_mm": distance,

                "lower_device_collision_mm3": (
                    lower_device_collision
                ),

                "upper_device_collision_mm3": (
                    upper_device_collision
                ),

                "upper_lower_collision_mm3": (
                    upper_lower_collision
                )
            })

        if (
            index % 10 == 0
            or index == sample_count
        ):

            print(
                f"Vertical assembly: "
                f"{index}/{sample_count}",
                flush=True
            )

    return {
        "sample_count": sample_count + 1,

        "max_lower_device_collision_mm3": (
            max_lower_device_collision
        ),

        "max_upper_device_collision_mm3": (
            max_upper_device_collision
        ),

        "max_upper_lower_collision_mm3": (
            max_upper_lower_collision
        ),

        "failed_samples": failed_samples,

        "sampled_vertical_assembly_valid": (
            not failed_samples
        )
    }


def create_print_orientation(
    shape,
    flip=False
):
    result = shape

    if flip:

        result = result.rotate(
            (0, 0, 0),
            (1, 0, 0),
            180
        )

    bb = result.BoundingBox()

    result = result.translate((
        -bb.xmin,
        -bb.ymin,
        -bb.zmin
    ))

    return result


def verify_print_layers(
    shape,
    layer_height,
    max_overhang_angle
):
    bb = shape.BoundingBox()

    sample_count = max(
        1,
        math.ceil(
            bb.zlen / layer_height
        )
    )

    actual_step = (
        bb.zlen / sample_count
    )

    allowed_offset = (
        actual_step
        * math.tan(
            math.radians(
                max_overhang_angle
            )
        )
    )

    previous_layer = None

    unsupported_layers = []

    for index in range(sample_count):

        z_min = (
            bb.zmin
            + index * actual_step
        )

        z_max = (
            bb.zmin
            + (index + 1) * actual_step
        )

        cutter = make_box(
            bb.xmin - MARGIN,
            bb.xmax + MARGIN,
            bb.ymin - MARGIN,
            bb.ymax + MARGIN,
            z_min,
            z_max
        )

        current_layer = shape.intersect(
            cutter
        )

        if previous_layer is not None:

            support = (
                previous_layer.translate(
                    (0, 0, actual_step)
                )
            )

            # Sampled approximation of lateral
            # support permitted by the angle.

            for dx, dy in [
                (allowed_offset, 0),
                (-allowed_offset, 0),
                (0, allowed_offset),
                (0, -allowed_offset)
            ]:

                shifted = (
                    previous_layer.translate(
                        (
                            dx,
                            dy,
                            actual_step
                        )
                    )
                )

                support = support.fuse(
                    shifted
                )

            unsupported = current_layer.cut(
                support
            )

            unsupported_volume = volume(
                unsupported
            )

            if unsupported_volume > TOLERANCE:

                unsupported_layers.append({
                    "z_mm": z_min,

                    "unsupported_volume_mm3": (
                        unsupported_volume
                    )
                })

        previous_layer = current_layer

        if (
            index % 20 == 0
            or index == sample_count - 1
        ):

            print(
                f"Print layer inspection: "
                f"{index + 1}/{sample_count}",
                flush=True
            )

    return {
        "inspection_layer_height_mm": (
            actual_step
        ),

        "max_overhang_angle_deg_from_vertical": (
            max_overhang_angle
        ),

        "unsupported_layers": (
            unsupported_layers
        ),

        "unsupported_layer_count": len(
            unsupported_layers
        ),

        "sampled_support_check_clear": (
            not unsupported_layers
        ),

        "exact_printability_verified": False
    }


def verify_geometry(
    lower,
    upper,
    complete_enclosure,
    device,
    access_paths,
    protected_z,
    box
):
    reconstructed = lower.fuse(
        upper
    ).clean()

    missing = volume(
        complete_enclosure.cut(
            reconstructed
        )
    )

    unexpected = volume(
        reconstructed.cut(
            complete_enclosure
        )
    )

    bb = box.BoundingBox()

    protected_region = make_box(
        bb.xmin - MARGIN,
        bb.xmax + MARGIN,
        bb.ymin - MARGIN,
        bb.ymax + MARGIN,
        bb.zmin - MARGIN,
        protected_z
    )

    protected_original = (
        complete_enclosure.intersect(
            protected_region
        )
    )

    protected_lower = lower.intersect(
        protected_region
    )

    protected_missing = volume(
        protected_original.cut(
            protected_lower
        )
    )

    report = {
        "lower_geometry_valid": (
            lower.isValid()
        ),

        "upper_geometry_valid": (
            upper.isValid()
        ),

        "lower_solid_count": len(
            lower.Solids()
        ),

        "upper_solid_count": len(
            upper.Solids()
        ),

        "lower_device_collision_mm3": (
            calculate_collision(
                lower,
                device
            )
        ),

        "upper_device_collision_mm3": (
            calculate_collision(
                upper,
                device
            )
        ),

        "lower_access_collision_mm3": (
            calculate_collision(
                lower,
                access_paths
            )
        ),

        "upper_access_collision_mm3": (
            calculate_collision(
                upper,
                access_paths
            )
        ),

        "lower_upper_collision_mm3": volume(
            lower.intersect(upper)
        ),

        "missing_material_mm3": missing,

        "unexpected_material_mm3": unexpected,

        "protected_lower_missing_mm3": (
            protected_missing
        )
    }

    collision_keys = [
        "lower_device_collision_mm3",
        "upper_device_collision_mm3",
        "lower_access_collision_mm3",
        "upper_access_collision_mm3",
        "lower_upper_collision_mm3",
        "missing_material_mm3",
        "unexpected_material_mm3",
        "protected_lower_missing_mm3"
    ]

    report["geometry_valid"] = all([
        report["lower_geometry_valid"],
        report["upper_geometry_valid"],

        report["lower_solid_count"] == 1,
        report["upper_solid_count"] == 1,

        all(
            report[key] <= TOLERANCE
            for key in collision_keys
        )
    ])

    return report


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--enclosure",
        required=True
    )

    parser.add_argument(
        "--box",
        required=True
    )

    parser.add_argument(
        "--device",
        required=True
    )

    parser.add_argument(
        "--holes",
        required=True
    )

    parser.add_argument(
        "--access-paths",
        required=True
    )

    parser.add_argument(
        "--lid-thickness",
        type=float,
        default=2.0
    )

    parser.add_argument(
        "--split-margin",
        type=float,
        default=0.1
    )

    parser.add_argument(
        "--transition-margin",
        type=float,
        default=0.5
    )

    parser.add_argument(
        "--inspection-step",
        type=float,
        default=0.5
    )

    parser.add_argument(
        "--print-layer-height",
        type=float,
        default=0.2
    )

    parser.add_argument(
        "--max-overhang-angle",
        type=float,
        default=45.0
    )

    parser.add_argument(
        "--output",
        default="printable_split_results"
    )

    args = parser.parse_args()

    for value in [
        args.lid_thickness,
        args.split_margin,
        args.transition_margin,
        args.inspection_step,
        args.print_layer_height
    ]:

        if not math.isfinite(value) or value <= 0:
            raise ValueError(
                "Dimensions and steps must "
                "be positive."
            )

    if not (
        0 <= args.max_overhang_angle < 90
    ):
        raise ValueError(
            "Invalid overhang angle."
        )

    output = Path(args.output)

    output.mkdir(
        parents=True,
        exist_ok=True
    )

    report_path = (
        output / "printable_split_report.json"
    )

    report = {
        "generation_status": "started",

        "final_geometry_valid": False,

        "physical_assembly_verified": False,

        "printability_verified": False,

        "connection_structure_generated": False,

        "global_wall_thickness_verified": False
    }

    try:

        print(
            "Loading enclosure geometry...",
            flush=True
        )

        enclosure = load_shape(
            args.enclosure
        )

        box = load_shape(
            args.box
        )

        device = load_shape(
            args.device
        )

        access_paths = load_shape(
            args.access_paths
        )

        hole_report = json.loads(
            Path(args.holes).read_text(
                encoding="utf-8"
            )
        )

        pcb_bottom, pcb_top = (
            get_pcb_bounds(
                hole_report
            )
        )

        protected_z = pcb_bottom

        print(
            f"PCB bottom: "
            f"{pcb_bottom:.4f} mm"
        )

        print(
            f"PCB top: "
            f"{pcb_top:.4f} mm"
        )

        print(
            "\nIdentifying interface regions...",
            flush=True
        )

        regions = identify_interface_regions(
            access_paths,
            box,
            args.split_margin
        )

        layout = calculate_split_layout(
            regions,
            box,
            pcb_top,
            protected_z,
            args.lid_thickness,
            args.transition_margin
        )

        layout = resolve_overlapping_regions(
            layout
        )

        report["layout"] = layout

        print(
            f"Split mode: {layout['mode']}"
        )

        print(
            f"Base split height: "
            f"{layout['base_split_z']:.4f} mm"
        )

        print(
            "\nGenerating split enclosure...",
            flush=True
        )

        (
            lower,
            upper,
            complete_enclosure,
            lower_region
        ) = generate_split(
            enclosure,
            box,
            layout,
            args.lid_thickness
        )

        print(
            "\nVerifying interface splits...",
            flush=True
        )

        interface_results = (
            verify_interface_splits(
                layout,
                lower_region,
                access_paths,
                box
            )
        )

        report["interface_verification"] = (
            interface_results
        )

        all_interfaces_split = all(
            item["interface_split_valid"]
            for item in interface_results
        )

        report["all_interfaces_split"] = (
            all_interfaces_split
        )

        print(
            "\nVerifying geometry...",
            flush=True
        )

        geometry_report = verify_geometry(
            lower,
            upper,
            complete_enclosure,
            device,
            access_paths,
            protected_z,
            box
        )

        report["geometry_verification"] = (
            geometry_report
        )

        print(
            "\nVerifying vertical assembly...",
            flush=True
        )

        assembly_report = (
            verify_vertical_assembly(
                lower,
                upper,
                device,
                box,
                args.inspection_step
            )
        )

        report["assembly_verification"] = (
            assembly_report
        )

        lower_print = (
            create_print_orientation(
                lower,
                flip=False
            )
        )

        upper_print = (
            create_print_orientation(
                upper,
                flip=True
            )
        )

        assembly = cq.Compound.makeCompound([
            lower,
            upper
        ])

        assembly_with_device = (
            cq.Compound.makeCompound([
                lower,
                upper,
                device
            ])
        )

        exported_shapes = {
            "lower_enclosure.step": lower,

            "upper_enclosure.step": upper,

            "split_assembly.step": assembly,

            "split_assembly_with_device.step": (
                assembly_with_device
            ),

            "lower_print.step": lower_print,

            "upper_print.step": upper_print,

            "split_region.step": lower_region
        }

        for filename, shape in (
            exported_shapes.items()
        ):

            cq.exporters.export(
                shape,
                str(output / filename)
            )

        print(
            "\nInspecting lower print layers...",
            flush=True
        )

        lower_print_report = (
            verify_print_layers(
                lower_print,
                args.print_layer_height,
                args.max_overhang_angle
            )
        )

        report["lower_print_verification"] = (
            lower_print_report
        )

        print(
            "\nInspecting upper print layers...",
            flush=True
        )

        upper_print_report = (
            verify_print_layers(
                upper_print,
                args.print_layer_height,
                args.max_overhang_angle
            )
        )

        report["upper_print_verification"] = (
            upper_print_report
        )

        geometry_valid = all([
            all_interfaces_split,

            geometry_report[
                "geometry_valid"
            ],

            assembly_report[
                "sampled_vertical_assembly_valid"
            ]
        ])

        support_check_clear = all([
            lower_print_report[
                "sampled_support_check_clear"
            ],

            upper_print_report[
                "sampled_support_check_clear"
            ]
        ])

        report["final_geometry_valid"] = (
            geometry_valid
        )

        report["sampled_support_check_clear"] = (
            support_check_clear
        )

        report["generation_status"] = (
            "candidate_generated"
            if geometry_valid
            else "verification_failed"
        )

        summary = {
            "split_mode": layout["mode"],

            "interface_count": len(
                interface_results
            ),

            "all_interfaces_split": (
                all_interfaces_split
            ),

            "lower_solid_count": (
                geometry_report[
                    "lower_solid_count"
                ]
            ),

            "upper_solid_count": (
                geometry_report[
                    "upper_solid_count"
                ]
            ),

            "geometry_valid": (
                geometry_report[
                    "geometry_valid"
                ]
            ),

            "sampled_vertical_assembly_valid": (
                assembly_report[
                    "sampled_vertical_assembly_valid"
                ]
            ),

            "lower_unsupported_layer_count": (
                lower_print_report[
                    "unsupported_layer_count"
                ]
            ),

            "upper_unsupported_layer_count": (
                upper_print_report[
                    "unsupported_layer_count"
                ]
            ),

            "sampled_support_check_clear": (
                support_check_clear
            ),

            "final_geometry_valid": (
                geometry_valid
            ),

            "printability_verified": False,

            "connection_structure_generated": False
        }

        report["summary"] = summary

        print(
            "\n--- Printable Split Verification ---"
        )

        for key, value in summary.items():

            print(f"{key}: {value}")

        if not geometry_valid:

            raise RuntimeError(
                "Split geometry or assembly "
                "verification failed."
            )

        if not support_check_clear:

            print(
                "\nWARNING: Unsupported print "
                "regions detected. "
                "Candidate is not yet approved "
                "for printing."
            )

        else:

            print(
                "\nSampled support inspection "
                "completed successfully."
            )

        print(
            "\nCandidate STEP files exported."
        )

    except Exception as error:

        report["generation_status"] = "failed"

        report["error"] = str(error)

        raise

    finally:

        report_path.write_text(
            json.dumps(report, indent=4),
            encoding="utf-8"
        )

        print(
            f"\nReport: {report_path}"
        )


if __name__ == "__main__":

    main()