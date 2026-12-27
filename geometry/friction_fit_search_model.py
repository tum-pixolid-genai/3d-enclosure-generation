import argparse
import json
from pathlib import Path

import cadquery as cq

from geometry.enclosure_split_model import (
    load_shape,
    make_box,
    get_pcb_bounds,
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


def prepare_solids(shape):
    return [
        (solid, bounds_tuple(solid))
        for solid in shape.Solids()
    ]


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


def search_side(
    side,
    bb,
    lower,
    upper,
    device_solids,
    access_solids,
    split_z,
    tab_width,
    tab_thickness,
    insertion_depth,
    min_wall,
    gap,
    search_step,
    max_inward,
    tolerance,
    root_height,
    root_overlap,
    offset_step
):
    if side.startswith("x"):
        side_min = bb.ymin
        side_max = bb.ymax
    else:
        side_min = bb.xmin
        side_max = bb.xmax

    candidates = []

    rejected = {
        "device_collision": 0,
        "access_collision": 0,
        "lower_collision": 0,
        "insufficient_wall": 0,
        "root_device_collision": 0,
        "root_access_collision": 0,
        "insufficient_root_connection": 0,
        "insufficient_upper_height": 0
    }

    start = side_min + min_wall

    while start + tab_width <= side_max - min_wall:

        end = start + tab_width
        wall_offset = min_wall

        while wall_offset <= max_inward + 0.000001:

            tab_offset = wall_offset + gap

            tab = make_local_box(
                side,
                bb,
                start,
                end,
                tab_offset,
                tab_offset + tab_thickness,
                split_z - insertion_depth,
                split_z
            )

            if collision_volume(
                tab, device_solids
            ) > tolerance:
                rejected["device_collision"] += 1
                wall_offset += offset_step
                continue

            if collision_volume(
                tab, access_solids
            ) > tolerance:
                rejected["access_collision"] += 1
                wall_offset += offset_step
                continue

            lower_collision = max(
                0.0,
                tab.intersect(lower).Volume()
            )

            if lower_collision > tolerance:
                rejected["lower_collision"] += 1
                wall_offset += offset_step
                continue

            wall_probe = make_local_box(
                side,
                bb,
                start,
                end,
                0.0,
                wall_offset,
                split_z - insertion_depth,
                split_z
            )

            wall_material = lower.intersect(
                wall_probe
            ).Volume()

            wall_ratio = (
                wall_material / wall_probe.Volume()
            )

            if wall_ratio < 0.999:
                rejected["insufficient_wall"] += 1
                wall_offset += offset_step
                continue

            if split_z + root_height > bb.zmax:
                rejected["insufficient_upper_height"] += 1
                wall_offset += offset_step
                continue

            root_start = max(
                0.0,
                wall_offset - root_overlap
            )

            root_end = (
                tab_offset + tab_thickness
            )

            root = make_local_box(
                side,
                bb,
                start,
                end,
                root_start,
                root_end,
                split_z,
                split_z + root_height
            )

            if collision_volume(
                root, device_solids
            ) > tolerance:
                rejected["root_device_collision"] += 1
                wall_offset += offset_step
                continue

            if collision_volume(
                root, access_solids
            ) > tolerance:
                rejected["root_access_collision"] += 1
                wall_offset += offset_step
                continue

            root_material = upper.intersect(
                root
            ).Volume()

            root_ratio = (
                root_material / root.Volume()
            )

            anchor = make_local_box(
                side,
                bb,
                start,
                end,
                root_start,
                wall_offset,
                split_z,
                split_z + root_height
            )

            anchor_material = upper.intersect(
                anchor
            ).Volume()

            anchor_ratio = (
                anchor_material / anchor.Volume()
            )

            if anchor_ratio < 0.999:
                rejected[
                    "insufficient_root_connection"
                ] += 1

                wall_offset += offset_step
                continue

            additional_root_volume = max(
                0.0,
                root.Volume() - root_material
            )

            candidates.append({
                "side": side,

                "start_mm": round(start, 4),
                "end_mm": round(end, 4),

                "center_mm": round(
                    (start + end) / 2, 4
                ),

                "wall_offset_mm": round(
                    wall_offset, 4
                ),

                "tab_offset_mm": round(
                    tab_offset, 4
                ),

                "wall_material_ratio": wall_ratio,

                "root_material_ratio": root_ratio,

                "root_anchor_ratio": anchor_ratio,

                "root_height_mm": root_height,

                "root_overlap_mm": root_overlap,

                "additional_root_volume_mm3": (
                    additional_root_volume
                ),

                "lower_collision_mm3": (
                    lower_collision
                ),

                "requires_root_extension": (
                    additional_root_volume > tolerance
                )
            })

            break

        start += search_step

    print(
        f"    {side} rejection statistics:",
        flush=True
    )

    for reason, count in rejected.items():
        if count > 0:
            print(
                f"      {reason}: {count}",
                flush=True
            )

    return candidates, rejected


def search_split_heights(
    enclosure,
    box,
    device,
    access_paths,
    pcb_top,
    lid_thickness,
    tab_width,
    tab_thickness,
    insertion_depth,
    min_wall,
    gap,
    search_step,
    height_step,
    max_inward,
    tolerance,
    root_height,
    root_overlap,
    offset_step
):
    bb = box.BoundingBox()

    device_solids = prepare_solids(device)
    access_solids = prepare_solids(access_paths)

    results = []

    split_z = max(
        pcb_top,
        bb.zmin + insertion_depth + min_wall
    )

    max_split_z = (
        bb.zmax - lid_thickness - 1.0
    )

    while split_z <= max_split_z:

        print(
            f"\nTesting split Z = {split_z:.3f} mm",
            flush=True
        )

        lower, upper, lid = generate_split_enclosure(
            enclosure,
            box,
            split_z,
            lid_thickness
        )

        if (
            not lower.isValid()
            or not upper.isValid()
            or len(lower.Solids()) != 1
            or len(upper.Solids()) != 1
        ):
            print("Invalid split geometry.")
            split_z += height_step
            continue

        candidates = []
        rejection_statistics = {}

        for side in ("x-", "x+", "y-", "y+"):

            side_candidates, side_rejected = search_side(
                side,
                bb,
                lower,
                upper,
                device_solids,
                access_solids,
                split_z,
                tab_width,
                tab_thickness,
                insertion_depth,
                min_wall,
                gap,
                search_step,
                max_inward,
                tolerance,
                root_height,
                root_overlap,
                offset_step
            )

            candidates.extend(side_candidates)

            rejection_statistics[side] = (
                side_rejected
            )

            print(
                f"  {side}: "
                f"{len(side_candidates)} candidates",
                flush=True
            )

        results.append({
            "split_z_mm": round(split_z, 4),

            "candidate_count": len(candidates),

            "available_sides": sorted({
                item["side"]
                for item in candidates
            }),

            "rejection_statistics": (
                rejection_statistics
            ),

            "candidates": candidates
        })

        split_z += height_step

    return results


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
        "--height-step",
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

    args = parser.parse_args()

    if min(
        args.tab_width,
        args.tab_thickness,
        args.insertion_depth,
        args.min_wall,
        args.search_step,
        args.height_step,
        args.max_inward,
        args.root_height,
        args.root_overlap,
        args.offset_step
    ) <= 0:
        parser.error(
            "Dimensions and steps must be positive."
        )

    if args.gap < 0:
        parser.error(
            "Negative gap is not supported "
            "during initial space search."
        )

    if args.max_inward < args.min_wall:
        parser.error(
            "Maximum inward distance must not "
            "be smaller than minimum wall thickness."
        )

    source = Path(args.input)
    output = Path(args.output)

    output.mkdir(
        parents=True,
        exist_ok=True
    )

    print(
        "Friction-fit space search V2",
        flush=True
    )

    print("Loading geometry...", flush=True)

    enclosure = load_shape(
        source / "enclosure_with_screw_holes.step"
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

    hole_report = json.loads(
        (
            source / "mounting_hole_report.json"
        ).read_text(encoding="utf-8")
    )

    split_report = json.loads(
        (
            source / "enclosure_split_report.json"
        ).read_text(encoding="utf-8")
    )

    pcb_bottom, pcb_top = get_pcb_bounds(
        hole_report
    )

    print(f"PCB top: {pcb_top:.3f} mm")

    print(
        "Starting friction-fit space search...",
        flush=True
    )

    results = search_split_heights(
        enclosure,
        box,
        device,
        access_paths,
        pcb_top,
        split_report["lid_thickness_mm"],
        args.tab_width,
        args.tab_thickness,
        args.insertion_depth,
        args.min_wall,
        args.gap,
        args.search_step,
        args.height_step,
        args.max_inward,
        0.01,
        args.root_height,
        args.root_overlap,
        args.offset_step
    )

    ranked = sorted(
        results,
        key=lambda item: (
            len(item["available_sides"]),
            item["candidate_count"]
        ),
        reverse=True
    )

    feasible_results = [
        item for item in ranked
        if item["candidate_count"] > 0
    ]

    total_rejections = {}

    for result in results:
        for side_statistics in (
            result["rejection_statistics"].values()
        ):
            for reason, count in side_statistics.items():
                total_rejections[reason] = (
                    total_rejections.get(reason, 0)
                    + count
                )

    report = {
        "search_version": 2,

        "parameters": vars(args),

        "pcb_bottom_z_mm": pcb_bottom,

        "pcb_top_z_mm": pcb_top,

        "tested_split_count": len(results),

        "feasible_split_count": len(
            feasible_results
        ),

        "best_sampled_split": (
            feasible_results[0]
            if feasible_results else None
        ),

        "total_rejection_statistics": (
            total_rejections
        ),

        "results": results,

        "friction_fit_generated": False,

        "closure_path_verified": False,

        "global_wall_thickness_verified": False,

        "physical_assembly_verified": False,

        "printability_verified": False
    }

    report_path = (
        output / "friction_fit_search_report.json"
    )

    report_path.write_text(
        json.dumps(report, indent=4),
        encoding="utf-8"
    )

    print("\n--- Search Summary ---")

    for item in ranked:
        print(
            f"Z = {item['split_z_mm']:.3f} mm | "
            f"Candidates: {item['candidate_count']} | "
            f"Sides: {item['available_sides']}"
        )

    print("\n--- Total Rejection Statistics ---")

    for reason, count in sorted(
        total_rejections.items(),
        key=lambda item: item[1],
        reverse=True
    ):
        print(f"{reason}: {count}")

    if not feasible_results:
        print(
            "\nNo suitable positions found "
            "under the current search constraints."
        )
    else:
        print(
            "\nBest sampled split height:",
            feasible_results[0]["split_z_mm"]
        )

        print(
            "Available sides:",
            feasible_results[0]["available_sides"]
        )

        print(
            "Candidate count:",
            feasible_results[0]["candidate_count"]
        )

    print(f"\nReport: {report_path}")


if __name__ == "__main__":
    main()