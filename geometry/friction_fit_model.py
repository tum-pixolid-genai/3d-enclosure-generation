import argparse
import json
from itertools import combinations
from pathlib import Path

import cadquery as cq

from geometry.enclosure_split_model import (
    load_shape,
    make_box,
    generate_split_enclosure
)


def bounds_tuple(shape):
    bb = shape.BoundingBox()

    return (
        bb.xmin, bb.xmax,
        bb.ymin, bb.ymax,
        bb.zmin, bb.zmax
    )


def bounds_overlap(a, b, tolerance=0.000001):
    return all(
        min(a[i + 1], b[i + 1])
        - max(a[i], b[i]) > tolerance
        for i in (0, 2, 4)
    )


def prepare_solids(shape):
    return [
        (solid, bounds_tuple(solid))
        for solid in shape.Solids()
    ]


def collision_volume(shape, solids):
    bounds = bounds_tuple(shape)
    total = 0.0

    for solid, solid_bounds in solids:
        if bounds_overlap(bounds, solid_bounds):
            total += max(
                0.0,
                shape.intersect(solid).Volume()
            )

    return total


def make_local_box(
    side,
    bb,
    start,
    end,
    inward_start,
    inward_end,
    zmin,
    zmax
):
    if side == "x-":
        return make_box(
            bb.xmin + inward_start,
            bb.xmin + inward_end,
            start, end,
            zmin, zmax
        )

    if side == "x+":
        return make_box(
            bb.xmax - inward_end,
            bb.xmax - inward_start,
            start, end,
            zmin, zmax
        )

    if side == "y-":
        return make_box(
            start, end,
            bb.ymin + inward_start,
            bb.ymin + inward_end,
            zmin, zmax
        )

    if side == "y+":
        return make_box(
            start, end,
            bb.ymax - inward_end,
            bb.ymax - inward_start,
            zmin, zmax
        )

    raise ValueError(f"Unknown side: {side}")


def local_point(side, bb, along, inward, z):
    if side == "x-":
        return cq.Vector(
            bb.xmin + inward,
            along,
            z
        )

    if side == "x+":
        return cq.Vector(
            bb.xmax - inward,
            along,
            z
        )

    if side == "y-":
        return cq.Vector(
            along,
            bb.ymin + inward,
            z
        )

    if side == "y+":
        return cq.Vector(
            along,
            bb.ymax - inward,
            z
        )

    raise ValueError(f"Unknown side: {side}")


def make_profile_prism(
    side,
    bb,
    start,
    end,
    profile
):
    points = [
        local_point(
            side,
            bb,
            start,
            inward,
            z
        )
        for inward, z in profile
    ]

    wire = cq.Wire.makePolygon(
        points + [points[0]]
    )

    width = end - start

    if side.startswith("x"):
        direction = cq.Vector(
            0, width, 0
        )
    else:
        direction = cq.Vector(
            width, 0, 0
        )

    return cq.Solid.extrudeLinear(
        wire,
        [],
        direction
    ).clean()


def find_pairs(candidates, min_spacing):
    pairs = []

    for a, b in combinations(candidates, 2):

        a, b = sorted(
            (a, b),
            key=lambda c: c["start_mm"]
        )

        spacing = (
            b["start_mm"] - a["end_mm"]
        )

        if spacing >= min_spacing:
            pairs.append((a, b))

    return pairs


def candidate_position(candidate, bb):
    side = candidate["side"]
    center = candidate["center_mm"]

    if side == "x-":
        return bb.xmin, center

    if side == "x+":
        return bb.xmax, center

    if side == "y-":
        return center, bb.ymin

    if side == "y+":
        return center, bb.ymax

    raise ValueError(f"Unknown side: {side}")


def candidates_compatible(a, b, min_spacing):
    if a["side"] != b["side"]:
        return True

    spacing = max(
        b["start_mm"] - a["end_mm"],
        a["start_mm"] - b["end_mm"]
    )

    return spacing >= min_spacing


def layout_score(layout, bb):
    import math

    positions = [
        candidate_position(candidate, bb)
        for candidate in layout
    ]

    box_center_x = (bb.xmin + bb.xmax) / 2
    box_center_y = (bb.ymin + bb.ymax) / 2

    center_x = sum(p[0] for p in positions) / len(positions)
    center_y = sum(p[1] for p in positions) / len(positions)

    center_error = math.hypot(
        center_x - box_center_x,
        center_y - box_center_y
    )

    distances = [
        math.hypot(a[0] - b[0], a[1] - b[1])
        for a, b in combinations(positions, 2)
    ]

    span_x = (
        max(p[0] for p in positions)
        - min(p[0] for p in positions)
    )

    span_y = (
        max(p[1] for p in positions)
        - min(p[1] for p in positions)
    )

    sides = {candidate["side"] for candidate in layout}

    opposite_pairs = sum([
        {"x-", "x+"}.issubset(sides),
        {"y-", "y+"}.issubset(sides)
    ])

    return (
        sum(distances) / len(distances)
        + 2.0 * min(distances)
        + span_x
        + span_y
        - 3.0 * center_error
        + 10.0 * opposite_pairs
        + 5.0 * len(sides)
    )


def select_layouts(
    candidates,
    bb,
    min_spacing,
    max_layouts
):
    import heapq

    layouts = []
    serial = 0

    for layout in combinations(candidates, 4):

        sides = {
            candidate["side"]
            for candidate in layout
        }

        if len(sides) < 2:
            continue

        if not any([
            {"x-", "x+"}.issubset(sides),
            {"y-", "y+"}.issubset(sides)
        ]):
            continue

        if not all(
            candidates_compatible(a, b, min_spacing)
            for a, b in combinations(layout, 2)
        ):
            continue

        score = layout_score(layout, bb)

        item = (
            score,
            serial,
            list(layout)
        )

        serial += 1

        if len(layouts) < max_layouts:
            heapq.heappush(layouts, item)

        elif score > layouts[0][0]:
            heapq.heapreplace(layouts, item)

    return [
        {
            "score": score,
            "tabs": tabs
        }
        for score, _, tabs in sorted(
            layouts,
            reverse=True
        )
    ]


def generate_tab(
    candidate,
    bb,
    split_z,
    tab_thickness,
    insertion_depth,
    chamfer
):
    side = candidate["side"]

    start = candidate["start_mm"]
    end = candidate["end_mm"]

    outer = candidate["tab_offset_mm"]
    inner = outer + tab_thickness

    bottom = split_z - insertion_depth

    profile = [
        (
            outer + chamfer,
            bottom
        ),
        (
            inner - chamfer,
            bottom
        ),
        (
            inner,
            bottom + chamfer
        ),
        (
            inner,
            split_z
        ),
        (
            outer,
            split_z
        ),
        (
            outer,
            bottom + chamfer
        )
    ]

    return make_profile_prism(
        side,
        bb,
        start,
        end,
        profile
    )


def generate_root(
    candidate,
    bb,
    split_z,
    tab_thickness
):
    side = candidate["side"]

    start = candidate["start_mm"]
    end = candidate["end_mm"]

    wall = candidate["wall_offset_mm"]
    tab_offset = candidate["tab_offset_mm"]

    root_height = candidate[
        "root_height_mm"
    ]

    root_overlap = candidate[
        "root_overlap_mm"
    ]

    anchor_start = max(
        0.0,
        wall - root_overlap
    )

    inner = (
        tab_offset + tab_thickness
    )

    profile = [
        (
            anchor_start,
            split_z
        ),
        (
            inner,
            split_z
        ),
        (
            wall,
            split_z + root_height
        ),
        (
            anchor_start,
            split_z + root_height
        )
    ]

    return make_profile_prism(
        side,
        bb,
        start,
        end,
        profile
    )


def generate_connection(
    upper,
    layout,
    bb,
    split_z,
    tab_thickness,
    insertion_depth,
    chamfer
):
    tabs = []
    roots = []
    connections = []

    modified_upper = upper

    for index, candidate in enumerate(
        layout, start=1
    ):
        tab = generate_tab(
            candidate,
            bb,
            split_z,
            tab_thickness,
            insertion_depth,
            chamfer
        )

        root = generate_root(
            candidate,
            bb,
            split_z,
            tab_thickness
        )

        connection = root.fuse(
            tab
        ).clean()

        if (
            not connection.isValid()
            or len(connection.Solids()) != 1
        ):
            raise RuntimeError(
                f"Invalid connection {index}"
            )

        root_overlap_volume = (
            root.intersect(
                upper
            ).Volume()
        )

        if root_overlap_volume <= 0.01:
            raise RuntimeError(
                f"Connection {index} "
                "has insufficient root overlap."
            )

        modified_upper = (
            modified_upper.fuse(
                connection
            ).clean()
        )

        tabs.append(tab)
        roots.append(root)
        connections.append(connection)

    return (
        modified_upper,
        tabs,
        roots,
        connections
    )


def verify_vertical_path(
    moving,
    stationary_models,
    travel,
    step,
    tolerance
):
    prepared_models = {
        name: prepare_solids(shape)
        for name, shape
        in stationary_models.items()
    }

    max_collisions = {
        name: 0.0
        for name in stationary_models
    }

    sample_count = 0

    intervals = max(
        1,
        int(
            __import__("math").ceil(
                travel / step
            )
        )
    )

    for index in range(intervals + 1):

        offset = travel * (
            1.0 - index / intervals
        )

        translated = moving.translate(
            cq.Vector(
                0, 0, offset
            )
        )

        sample_count += 1

        for name, solids in (
            prepared_models.items()
        ):
            collision = collision_volume(
                translated,
                solids
            )

            max_collisions[name] = max(
                max_collisions[name],
                collision
            )

            if collision > tolerance:
                return {
                    "passed": False,
                    "sample_count": sample_count,
                    "first_failed_offset_mm": (
                        offset
                    ),
                    "failed_model": name,
                    "max_collision_mm3": (
                        max_collisions
                    )
                }

    return {
        "passed": True,
        "sample_count": sample_count,
        "first_failed_offset_mm": None,
        "failed_model": None,
        "max_collision_mm3": (
            max_collisions
        )
    }


def verify_final_geometry(
    original_upper,
    modified_upper,
    lower,
    device,
    access_paths,
    connections,
    box,
    tolerance
):
    device_solids = prepare_solids(
        device
    )

    access_solids = prepare_solids(
        access_paths
    )

    upper_device_collision = (
        collision_volume(
            modified_upper,
            device_solids
        )
    )

    lower_device_collision = (
        collision_volume(
            lower,
            device_solids
        )
    )

    upper_access_collision = (
        collision_volume(
            modified_upper,
            access_solids
        )
    )

    lower_access_collision = (
        collision_volume(
            lower,
            access_solids
        )
    )

    upper_lower_collision = max(
        0.0,
        modified_upper.intersect(
            lower
        ).Volume()
    )

    removed_upper_material = max(
        0.0,
        original_upper.cut(
            modified_upper
        ).Volume()
    )

    outside_box_volume = max(
        0.0,
        modified_upper.cut(
            box
        ).Volume()
    )

    connection_overlaps = []

    for a, b in combinations(
        connections, 2
    ):
        connection_overlaps.append(
            max(
                0.0,
                a.intersect(b).Volume()
            )
        )

    max_connection_overlap = max(
        connection_overlaps,
        default=0.0
    )

    report = {
        "tab_count": len(connections),

        "upper_geometry_valid": (
            modified_upper.isValid()
        ),

        "lower_geometry_valid": (
            lower.isValid()
        ),

        "upper_solid_count": len(
            modified_upper.Solids()
        ),

        "lower_solid_count": len(
            lower.Solids()
        ),

        "upper_device_collision_mm3": (
            upper_device_collision
        ),

        "lower_device_collision_mm3": (
            lower_device_collision
        ),

        "upper_access_collision_mm3": (
            upper_access_collision
        ),

        "lower_access_collision_mm3": (
            lower_access_collision
        ),

        "upper_lower_collision_mm3": (
            upper_lower_collision
        ),

        "removed_upper_material_mm3": (
            removed_upper_material
        ),

        "outside_box_volume_mm3": (
            outside_box_volume
        ),

        "max_connection_overlap_mm3": (
            max_connection_overlap
        ),

        "added_upper_volume_mm3": (
            modified_upper.Volume()
            - original_upper.Volume()
        )
    }

    report["geometry_valid"] = all([
        report["tab_count"] == 4,

        report["upper_geometry_valid"],
        report["lower_geometry_valid"],

        report["upper_solid_count"] == 1,
        report["lower_solid_count"] == 1,

        upper_device_collision <= tolerance,
        lower_device_collision <= tolerance,

        upper_access_collision <= tolerance,
        lower_access_collision <= tolerance,

        upper_lower_collision <= tolerance,

        removed_upper_material <= tolerance,

        outside_box_volume <= tolerance,

        max_connection_overlap <= tolerance
    ])

    return report


def export_results(
    output,
    lower,
    upper,
    tabs,
    roots,
    report
):
    cq.exporters.export(
        lower,
        str(
            output / "lower_enclosure.step"
        )
    )

    cq.exporters.export(
        upper,
        str(
            output / "upper_enclosure.step"
        )
    )

    cq.exporters.export(
        cq.Compound.makeCompound(tabs),
        str(
            output / "friction_fit_tabs.step"
        )
    )

    cq.exporters.export(
        cq.Compound.makeCompound(roots),
        str(
            output / "friction_fit_roots.step"
        )
    )

    cq.exporters.export(
        cq.Compound.makeCompound([
            lower,
            upper
        ]),
        str(
            output / "friction_fit_assembly.step"
        )
    )

    report_path = (
        output / "friction_fit_report.json"
    )

    report_path.write_text(
        json.dumps(report, indent=4),
        encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--input",
        default="boolean_results"
    )

    parser.add_argument(
        "--output",
        default="friction_fit_results"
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
        "--path-step",
        type=float,
        default=0.5
    )

    parser.add_argument(
        "--max-layouts",
        type=int,
        default=10
    )

    args = parser.parse_args()

    if (
        args.chamfer <= 0
        or args.min_spacing < 0
        or args.path_step <= 0
        or args.max_layouts <= 0
    ):
        parser.error(
            "Invalid generation parameters."
        )

    source = Path(args.input)
    output = Path(args.output)

    output.mkdir(
        parents=True,
        exist_ok=True
    )

    tolerance = 0.01

    print(
        "Friction-fit generation V3",
        flush=True
    )

    search_report_path = (
        output
        / "friction_fit_search_report.json"
    )

    if not search_report_path.exists():
        raise FileNotFoundError(
            "Existing V2 search report not found."
        )

    search_report = json.loads(
        search_report_path.read_text(
            encoding="utf-8"
        )
    )

    if search_report.get(
        "search_version"
    ) != 2:
        raise ValueError(
            "A V2 search report is required."
        )

    parameters = search_report[
        "parameters"
    ]

    tab_thickness = parameters[
        "tab_thickness"
    ]

    tab_width = parameters[
        "tab_width"
    ]

    insertion_depth = parameters[
        "insertion_depth"
    ]

    gap = parameters["gap"]

    if args.chamfer >= min(
        tab_thickness / 2,
        insertion_depth
    ):
        parser.error(
            "Chamfer is too large."
        )

    print("Loading geometry...", flush=True)

    enclosure = load_shape(
        source
        / "enclosure_with_screw_holes.step"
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
            source
            / "enclosure_split_report.json"
        ).read_text(
            encoding="utf-8"
        )
    )

    lid_thickness = split_report[
        "lid_thickness_mm"
    ]

    bb = box.BoundingBox()

    feasible_splits = sorted(
        [
            result
            for result
            in search_report["results"]
            if result["candidate_count"] > 0
        ],
        key=lambda item: item[
            "split_z_mm"
        ]
    )

    attempts = []

    for result in feasible_splits:

        split_z = result["split_z_mm"]

        print(
            f"\n===== Testing split Z = "
            f"{split_z:.3f} mm =====",
            flush=True
        )

        layouts = select_layouts(
            result["candidates"],
            bb,
            args.min_spacing,
            args.max_layouts
        )

        print(
            f"Selected layouts: {len(layouts)}",
            flush=True
        )

        if not layouts:
            continue

        lower, upper, lid = (
            generate_split_enclosure(
                enclosure,
                box,
                split_z,
                lid_thickness
            )
        )

        if (
            not lower.isValid()
            or not upper.isValid()
            or len(lower.Solids()) != 1
            or len(upper.Solids()) != 1
        ):
            attempts.append({
                "split_z_mm": split_z,
                "failure": "invalid_split"
            })

            continue

        device_travel = max(
            0.0,
            lower.BoundingBox().zmax
            - device.BoundingBox().zmin
            + 1.0
        )

        print(
            "Checking device insertion path...",
            flush=True
        )

        device_path = verify_vertical_path(
            device,
            {"lower": lower},
            device_travel,
            args.path_step,
            tolerance
        )

        print(
            f"Device insertion: "
            f"{device_path['passed']}",
            flush=True
        )

        if not device_path["passed"]:

            attempts.append({
                "split_z_mm": split_z,
                "failure": "device_insertion",
                "device_path": device_path
            })

            continue

        for layout_index, layout in enumerate(
            layouts, start=1
        ):
            print(
                f"\nGenerating layout "
                f"{layout_index}/{len(layouts)}",
                flush=True
            )

            try:
                (
                    modified_upper,
                    tabs,
                    roots,
                    connections
                ) = generate_connection(
                    upper,
                    layout["tabs"],
                    bb,
                    split_z,
                    tab_thickness,
                    insertion_depth,
                    args.chamfer
                )

                geometry_report = (
                    verify_final_geometry(
                        upper,
                        modified_upper,
                        lower,
                        device,
                        access_paths,
                        connections,
                        box,
                        tolerance
                    )
                )

            except Exception as error:

                attempts.append({
                    "split_z_mm": split_z,
                    "layout_index": layout_index,
                    "failure": str(error)
                })

                print(
                    f"Generation failed: {error}",
                    flush=True
                )

                continue

            print(
                f"Geometry valid: "
                f"{geometry_report['geometry_valid']}",
                flush=True
            )

            if not geometry_report[
                "geometry_valid"
            ]:
                attempts.append({
                    "split_z_mm": split_z,
                    "layout_index": layout_index,
                    "failure": "geometry",
                    "geometry": geometry_report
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

            print(
                "Checking upper closure path...",
                flush=True
            )

            closure_path = (
                verify_vertical_path(
                    modified_upper,
                    {
                        "lower": lower,
                        "device": device
                    },
                    closure_travel,
                    args.path_step,
                    tolerance
                )
            )

            print(
                f"Closure path: "
                f"{closure_path['passed']}",
                flush=True
            )

            if not closure_path["passed"]:

                attempts.append({
                    "split_z_mm": split_z,
                    "layout_index": layout_index,
                    "failure": "closure_path",
                    "closure_path": closure_path
                })

                continue

            report = {
                "generation_version": 3,

                "connection_type": (
                    "smooth_internal_friction_tabs"
                ),

                "split_z_mm": split_z,

                "tab_count": 4,

                "tab_width_mm": tab_width,

                "tab_thickness_mm": (
                    tab_thickness
                ),

                "insertion_depth_mm": (
                    insertion_depth
                ),

                "chamfer_mm": args.chamfer,

                "nominal_gap_mm": gap,

                "layout_score": layout["score"],

                "selected_tabs": layout["tabs"],

                "lower_connection_material_removed": (
                    False
                ),

                "lower_slots_generated": False,

                "hooks_generated": False,

                "ribs_generated": False,

                "geometry": geometry_report,

                "device_insertion_path": (
                    device_path
                ),

                "closure_path": closure_path,

                "path_sampling_step_mm": (
                    args.path_step
                ),

                "friction_fit_generated": True,

                "sampled_closure_path_passed": True,

                "continuous_closure_path_verified": (
                    False
                ),

                "assembly_coordinate_system_preserved": (
                    True
                ),

                "printing_orientation_applied": False,

                "global_wall_thickness_verified": False,

                "friction_force_verified": False,

                "physical_assembly_verified": False,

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

            print(
                "\n--- Final Verification ---"
            )

            for key, value in (
                geometry_report.items()
            ):
                print(f"{key}: {value}")

            print(
                f"\nSelected split: "
                f"{split_z:.3f} mm"
            )

            for index, candidate in enumerate(
                layout["tabs"], start=1
            ):
                print(
                    f"Tab {index}: "
                    f"{candidate['side']} | "
                    f"{candidate['start_mm']:.2f} "
                    f"to {candidate['end_mm']:.2f}"
                )

            print(
                "\nFriction-fit generation successful."
            )

            print(f"Output: {output}")

            return

    failure_report = {
        "generation_version": 3,

        "friction_fit_generated": False,

        "attempts": attempts,

        "physical_assembly_verified": False,

        "printability_verified": False
    }

    (
        output
        / "friction_fit_failure_report.json"
    ).write_text(
        json.dumps(
            failure_report,
            indent=4
        ),
        encoding="utf-8"
    )

    print(
        "\nNo tested layout passed "
        "all generation checks."
    )

    print(
        "See friction_fit_failure_report.json"
    )


if __name__ == "__main__":
    main()