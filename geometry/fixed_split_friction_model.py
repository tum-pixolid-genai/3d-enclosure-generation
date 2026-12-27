import argparse
import json
from pathlib import Path

import cadquery as cq

from geometry.enclosure_split_model import (
    load_shape
)

from geometry.friction_fit_search_model import (
    search_side,
    prepare_solids,
    make_local_box
)

from geometry.friction_fit_model import (
    select_layouts,
    generate_tab,
    generate_root,
    verify_final_geometry,
    verify_vertical_path,
    export_results
)

from geometry.printable_split_model import (
    create_print_orientation,
    verify_print_layers,
    verify_interface_splits
)


TOLERANCE = 0.01
EPSILON = 0.000001


def get_split_heights(layout):

    heights = {
        round(layout["base_split_z"], 8)
    }

    for region in layout["regions"]:
        heights.add(
            round(region["split_z"], 8)
        )

    return sorted(heights)


def verify_local_split(
    candidate,
    bb,
    split_z,
    lower_region,
    tab_thickness,
    insertion_depth,
    min_wall,
    tolerance
):

    side = candidate["side"]

    start = candidate["start_mm"]
    end = candidate["end_mm"]

    inward_end = (
        candidate["tab_offset_mm"]
        + tab_thickness
    )

    probe_height = 0.05

    below = make_local_box(
        side,
        bb,
        start,
        end,
        0.0,
        inward_end,
        split_z - probe_height,
        split_z
    )

    above = make_local_box(
        side,
        bb,
        start,
        end,
        0.0,
        inward_end,
        split_z,
        split_z + probe_height
    )

    below_missing = max(
        0.0,
        below.cut(lower_region).Volume()
    )

    above_overlap = max(
        0.0,
        above.intersect(lower_region).Volume()
    )

    return (
        below_missing <= EPSILON
        and above_overlap <= EPSILON
    )


def search_fixed_split(
    lower,
    upper,
    box,
    device,
    access_paths,
    lower_region,
    layout,
    parameters
):

    bb = box.BoundingBox()

    device_solids = prepare_solids(device)
    access_solids = prepare_solids(access_paths)

    heights = get_split_heights(layout)

    candidates = []
    statistics = []

    for split_z in heights:

        print(
            f"\nSearching fixed local split "
            f"Z = {split_z:.4f} mm",
            flush=True
        )

        for side in (
            "x-", "x+", "y-", "y+"
        ):

            found, rejected = search_side(
                side,
                bb,
                lower,
                upper,
                device_solids,
                access_solids,
                split_z,
                parameters["tab_width"],
                parameters["tab_thickness"],
                parameters["insertion_depth"],
                parameters["min_wall"],
                parameters["gap"],
                parameters["search_step"],
                parameters["max_inward"],
                TOLERANCE,
                parameters["root_height"],
                parameters["root_overlap"],
                parameters["offset_step"]
            )

            accepted = []

            for candidate in found:

                valid = verify_local_split(
                    candidate,
                    bb,
                    split_z,
                    lower_region,
                    parameters["tab_thickness"],
                    parameters["insertion_depth"],
                    parameters["min_wall"],
                    TOLERANCE
                )

                if not valid:
                    continue

                candidate["split_z_mm"] = split_z

                accepted.append(candidate)

            candidates.extend(accepted)

            statistics.append({
                "side": side,
                "split_z_mm": split_z,
                "raw_candidate_count": len(found),
                "accepted_candidate_count": len(
                    accepted
                ),
                "rejection_statistics": rejected
            })

            print(
                f"  {side}: "
                f"{len(accepted)} fixed-split candidates",
                flush=True
            )

    return candidates, statistics


def generate_fixed_connections(
    upper,
    layout,
    bb,
    parameters,
    chamfer
):

    modified_upper = upper

    tabs = []
    roots = []
    connections = []

    for index, candidate in enumerate(
        layout, start=1
    ):

        split_z = candidate["split_z_mm"]

        tab = generate_tab(
            candidate,
            bb,
            split_z,
            parameters["tab_thickness"],
            parameters["insertion_depth"],
            chamfer
        )

        root = generate_root(
            candidate,
            bb,
            split_z,
            parameters["tab_thickness"]
        )

        connection = root.fuse(tab).clean()

        if (
            not connection.isValid()
            or len(connection.Solids()) != 1
        ):
            raise RuntimeError(
                f"Invalid connection {index}"
            )

        root_overlap = root.intersect(
            upper
        ).Volume()

        if root_overlap <= TOLERANCE:
            raise RuntimeError(
                f"Insufficient root overlap: {index}"
            )

        modified_upper = modified_upper.fuse(
            connection
        ).clean()

        tabs.append(tab)
        roots.append(root)
        connections.append(connection)

    return (
        modified_upper,
        tabs,
        roots,
        connections
    )


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--input",
        default="boolean_results"
    )

    parser.add_argument(
        "--split",
        default="printable_split_results"
    )

    parser.add_argument(
        "--output",
        default="fixed_split_friction_results"
    )

    parser.add_argument(
        "--tab-width",
        type=float,
        default=10.0
    )

    parser.add_argument(
        "--tab-thickness",
        type=float,
        default=2.0
    )

    parser.add_argument(
        "--insertion-depth",
        type=float,
        default=3.0
    )

    parser.add_argument(
        "--min-wall",
        type=float,
        default=2.0
    )

    parser.add_argument(
        "--gap",
        type=float,
        default=0.0
    )

    parser.add_argument(
        "--search-step",
        type=float,
        default=2.0
    )

    parser.add_argument(
        "--max-inward",
        type=float,
        default=6.0
    )

    parser.add_argument(
        "--root-height",
        type=float,
        default=4.0
    )

    parser.add_argument(
        "--root-overlap",
        type=float,
        default=0.5
    )

    parser.add_argument(
        "--offset-step",
        type=float,
        default=0.5
    )

    parser.add_argument(
        "--chamfer",
        type=float,
        default=0.5
    )

    parser.add_argument(
        "--min-spacing",
        type=float,
        default=2.0
    )

    parser.add_argument(
        "--max-layouts",
        type=int,
        default=10
    )

    parser.add_argument(
        "--path-step",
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

    args = parser.parse_args()

    if min(
        args.tab_width,
        args.tab_thickness,
        args.insertion_depth,
        args.min_wall,
        args.search_step,
        args.max_inward,
        args.root_height,
        args.root_overlap,
        args.offset_step,
        args.chamfer,
        args.path_step,
        args.print_layer_height,
        args.max_layouts
    ) <= 0:
        parser.error(
            "Dimensions and steps must be positive."
        )

    if args.gap < 0 or args.min_spacing < 0:
        parser.error(
            "Gap and spacing must be non-negative."
        )

    if args.max_inward < args.min_wall:
        parser.error(
            "Maximum inward distance is too small."
        )

    if args.chamfer >= min(
        args.tab_thickness / 2,
        args.insertion_depth
    ):
        parser.error("Chamfer is too large.")

    if not 0 <= args.max_overhang_angle < 90:
        parser.error("Invalid overhang angle.")

    source = Path(args.input)
    split_source = Path(args.split)
    output = Path(args.output)

    if output.resolve() in {
        source.resolve(),
        split_source.resolve()
    }:
        parser.error(
            "Output must be a separate directory."
        )

    output.mkdir(
        parents=True,
        exist_ok=True
    )

    parameters = vars(args)

    print(
        "Fixed-split friction-fit generation",
        flush=True
    )

    print(
        "Loading existing split geometry...",
        flush=True
    )

    lower = load_shape(
        split_source / "lower_enclosure.step"
    )

    upper = load_shape(
        split_source / "upper_enclosure.step"
    )

    lower_region = load_shape(
        split_source / "split_region.step"
    )

    box = load_shape(
        source / "solid_box.step"
    )

    device = load_shape(
        source / "board_aligned.step"
    )

    access_paths = load_shape(
        source / "interface_access_paths.step"
    )

    split_report = json.loads(
        (
            split_source
            / "printable_split_report.json"
        ).read_text(encoding="utf-8")
    )

    if not split_report.get(
        "final_geometry_valid", False
    ):
        raise RuntimeError(
            "Original split geometry is invalid."
        )

    if not split_report.get(
        "all_interfaces_split", False
    ):
        raise RuntimeError(
            "Original interface split check failed."
        )

    layout = split_report["layout"]

    bb = box.BoundingBox()

    print(
        f"Split mode: {layout['mode']}"
    )

    print(
        f"Fixed split heights: "
        f"{get_split_heights(layout)}"
    )

    interface_results = verify_interface_splits(
        layout,
        lower_region,
        access_paths,
        box
    )

    if not all(
        item["interface_split_valid"]
        for item in interface_results
    ):
        raise RuntimeError(
            "Fixed interface verification failed."
        )

    candidates, statistics = search_fixed_split(
        lower,
        upper,
        box,
        device,
        access_paths,
        lower_region,
        layout,
        parameters
    )

    search_report = {
        "parameters": parameters,
        "split_layout": layout,
        "split_geometry_preserved": True,
        "candidate_count": len(candidates),
        "statistics": statistics,
        "candidates": candidates
    }

    (
        output / "fixed_split_search_report.json"
    ).write_text(
        json.dumps(search_report, indent=4),
        encoding="utf-8"
    )

    print(
        f"\nTotal candidates: {len(candidates)}"
    )

    layouts = select_layouts(
        candidates,
        bb,
        args.min_spacing,
        args.max_layouts
    )

    print(
        f"Selected layouts: {len(layouts)}"
    )

    attempts = []

    if layouts:

        device_travel = max(
            0.0,
            lower.BoundingBox().zmax
            - device.BoundingBox().zmin
            + 1.0
        )

        device_path = verify_vertical_path(
            device,
            {"lower": lower},
            device_travel,
            args.path_step,
            TOLERANCE
        )

        if not device_path["passed"]:
            raise RuntimeError(
                "Original device insertion failed."
            )

        lower_print = create_print_orientation(
            lower,
            flip=False
        )

        lower_print_report = verify_print_layers(
            lower_print,
            args.print_layer_height,
            args.max_overhang_angle
        )

        if not lower_print_report[
            "sampled_support_check_clear"
        ]:
            raise RuntimeError(
                "Original lower print check failed."
            )

        for index, selected in enumerate(
            layouts, start=1
        ):

            print(
                f"\nTesting layout "
                f"{index}/{len(layouts)}",
                flush=True
            )

            try:

                (
                    modified_upper,
                    tabs,
                    roots,
                    connections
                ) = generate_fixed_connections(
                    upper,
                    selected["tabs"],
                    bb,
                    parameters,
                    args.chamfer
                )

                geometry = verify_final_geometry(
                    upper,
                    modified_upper,
                    lower,
                    device,
                    access_paths,
                    connections,
                    box,
                    TOLERANCE
                )

                if not geometry["geometry_valid"]:

                    attempts.append({
                        "layout_index": index,
                        "failure": "geometry",
                        "geometry": geometry
                    })

                    continue

                closure_travel = max(
                    0.0,
                    max(
                        lower.BoundingBox().zmax,
                        device.BoundingBox().zmax
                    )
                    - modified_upper.BoundingBox().zmin
                    + 1.0
                )

                closure_path = verify_vertical_path(
                    modified_upper,
                    {
                        "lower": lower,
                        "device": device
                    },
                    closure_travel,
                    args.path_step,
                    TOLERANCE
                )

                if not closure_path["passed"]:

                    attempts.append({
                        "layout_index": index,
                        "failure": "closure_path",
                        "closure_path": closure_path
                    })

                    continue

                upper_print = create_print_orientation(
                    modified_upper,
                    flip=True
                )

                upper_print_report = verify_print_layers(
                    upper_print,
                    args.print_layer_height,
                    args.max_overhang_angle
                )

                if not upper_print_report[
                    "sampled_support_check_clear"
                ]:

                    attempts.append({
                        "layout_index": index,
                        "failure": "print_support",
                        "print_verification": (
                            upper_print_report
                        )
                    })

                    continue

                report = {
                    "connection_type": (
                        "fixed_split_friction_tabs"
                    ),
                    "parameters": parameters,
                    "split_layout": layout,
                    "split_geometry_preserved": True,
                    "lower_geometry_modified": False,
                    "tab_count": len(tabs),
                    "selected_tabs": selected["tabs"],
                    "layout_score": selected["score"],
                    "geometry": geometry,
                    "interface_verification": (
                        interface_results
                    ),
                    "all_interfaces_split": True,
                    "device_insertion_path": (
                        device_path
                    ),
                    "closure_path": closure_path,
                    "lower_print_verification": (
                        lower_print_report
                    ),
                    "upper_print_verification": (
                        upper_print_report
                    ),
                    "sampled_support_check_clear": True,
                    "friction_fit_generated": True,
                    "final_geometry_valid": True,
                    "continuous_closure_path_verified": (
                        False
                    ),
                    "global_wall_thickness_verified": (
                        False
                    ),
                    "physical_assembly_verified": False,
                    "friction_force_verified": False,
                    "printability_verified": False,
                    "previous_failed_attempts": attempts
                }

                export_results(
                    output,
                    lower,
                    modified_upper,
                    tabs,
                    roots,
                    report
                )

                cq.exporters.export(
                    lower_print,
                    str(output / "lower_print.step")
                )

                cq.exporters.export(
                    upper_print,
                    str(output / "upper_print.step")
                )

                print("\n--- Final Verification ---")

                for key, value in geometry.items():
                    print(f"{key}: {value}")

                print(
                    "Original split preserved: True"
                )

                print(
                    "All interfaces split: True"
                )

                print(
                    "Device insertion: True"
                )

                print(
                    "Closure path: True"
                )

                print(
                    "Sampled print support: True"
                )

                for number, candidate in enumerate(
                    selected["tabs"], start=1
                ):

                    print(
                        f"Tab {number}: "
                        f"{candidate['side']} | "
                        f"{candidate['start_mm']:.2f} "
                        f"to {candidate['end_mm']:.2f} | "
                        f"Z = "
                        f"{candidate['split_z_mm']:.4f}"
                    )

                print(
                    "\nFixed-split friction-fit successful."
                )

                print(f"Output: {output}")

                return

            except Exception as error:

                attempts.append({
                    "layout_index": index,
                    "failure": str(error)
                })

                print(
                    f"Layout failed: {error}",
                    flush=True
                )

    failure_report = {
        "split_geometry_preserved": True,
        "candidate_count": len(candidates),
        "layout_count": len(layouts),
        "friction_fit_generated": False,
        "attempts": attempts,
        "physical_assembly_verified": False,
        "printability_verified": False
    }

    (
        output / "fixed_split_failure_report.json"
    ).write_text(
        json.dumps(failure_report, indent=4),
        encoding="utf-8"
    )

    print(
        "\nNo layout passed under the current parameters."
    )

    print(
        "Original split geometry was not changed."
    )

    raise SystemExit(1)


if __name__ == "__main__":
    main()
