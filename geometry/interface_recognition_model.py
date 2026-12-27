import argparse
import json
import re
from pathlib import Path

import cadquery as cq

from geometry.step_metadata_model import read_named_components
from geometry.pcb_recognition_model import recognize_pcb


INTERFACE_PATTERN = re.compile(
    r"usb|hdmi|ethernet|audio|jack|socket|gpio|"
    r"ffc|connector|displayport|vga|dvi|rj45|"
    r"header|micro.?sd|barrel|sata|thunderbolt",
    re.IGNORECASE
)


NON_INTERFACE_PATTERN = re.compile(
    r"controller|processor|memory|wireless|"
    r"pmic|passive|resistor|capacitor|"
    r"capicitor|buzzer|inductor|diode|"
    r"transistor|oscillator",
    re.IGNORECASE
)


TOP_INTERFACE_PATTERN = re.compile(
    r"gpio|ffc|header",
    re.IGNORECASE
)


def describe_bounds(bounds):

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


def normalize_component_name(name):

    normalized = name.strip().lower()

    normalized = re.sub(
        r"_(shield|housing|tongue|contact|"
        r"insert|pin)(_\d+)*$",
        "",
        normalized
    )

    return normalized


def bounding_box_distance(first, second):

    dx = max(
        0.0,
        first.xmin - second.xmax,
        second.xmin - first.xmax
    )

    dy = max(
        0.0,
        first.ymin - second.ymax,
        second.ymin - first.ymax
    )

    dz = max(
        0.0,
        first.zmin - second.zmax,
        second.zmin - first.zmax
    )

    return (dx ** 2 + dy ** 2 + dz ** 2) ** 0.5


def get_edge_distances(bounds, pcb_bounds):

    return {
        "x_negative": (
            bounds.xmin - pcb_bounds.xmin
        ),

        "x_positive": (
            pcb_bounds.xmax - bounds.xmax
        ),

        "y_negative": (
            bounds.ymin - pcb_bounds.ymin
        ),

        "y_positive": (
            pcb_bounds.ymax - bounds.ymax
        )
    }


def evaluate_component(
    component,
    pcb_bounds,
    edge_proximity_mm=1.0,
    minimum_component_size_mm=2.0
):

    name = component["name"]

    shape = component["shape"]

    bounds = shape.BoundingBox()

    edge_distances = get_edge_distances(
        bounds,
        pcb_bounds
    )

    nearby_edges = [
        direction
        for direction, distance
        in edge_distances.items()
        if distance <= edge_proximity_mm
    ]

    protruding_edges = [
        direction
        for direction, distance
        in edge_distances.items()
        if distance < -0.01
    ]

    semantic_match = bool(
        INTERFACE_PATTERN.search(name)
    )

    excluded_by_name = bool(
        NON_INTERFACE_PATTERN.search(name)
    )

    top_interface_hint = bool(
        TOP_INTERFACE_PATTERN.search(name)
    )

    horizontal_dimensions = [
        bounds.xlen,
        bounds.ylen
    ]

    sufficient_size = (
        min(horizontal_dimensions)
        >= minimum_component_size_mm
    )

    elongated_shape = (
        min(horizontal_dimensions) > 0
        and max(horizontal_dimensions)
        / min(horizontal_dimensions) >= 3.0
    )

    near_board_surface = (
        bounds.zmin <= pcb_bounds.zmax + 2.0
        and bounds.zmax >= pcb_bounds.zmin - 2.0
    )

    above_board = (
        bounds.zmax > pcb_bounds.zmax + 1.0
    )

    below_board = (
        bounds.zmin < pcb_bounds.zmin - 1.0
    )

    edge_geometry_candidate = (
        bool(nearby_edges)
        and sufficient_size
        and near_board_surface
    )

    top_geometry_candidate = (
        elongated_shape
        and sufficient_size
        and near_board_surface
        and above_board
    )

    if excluded_by_name:

        classification = "other_component"

        reason = "non_interface_name"

    elif semantic_match:

        classification = "semantic_interface"

        reason = "interface_name_match"

    elif edge_geometry_candidate:

        classification = "geometric_candidate"

        reason = "near_pcb_edge"

    elif top_geometry_candidate:

        classification = "geometric_candidate"

        reason = "elongated_component_above_pcb"

    else:

        classification = "other_component"

        reason = "insufficient_interface_evidence"

    return {
        "name": name,

        "normalized_name": (
            normalize_component_name(name)
        ),

        "classification": classification,

        "classification_reason": reason,

        "semantic_match": semantic_match,

        "excluded_by_name": excluded_by_name,

        "top_interface_hint": top_interface_hint,

        "bounds_mm": describe_bounds(bounds),

        "edge_distances_mm": edge_distances,

        "nearby_edges": nearby_edges,

        "protruding_edges": protruding_edges,

        "sufficient_size": sufficient_size,

        "elongated_shape": elongated_shape,

        "near_board_surface": near_board_surface,

        "above_board": above_board,

        "below_board": below_board,

        "edge_geometry_candidate": (
            edge_geometry_candidate
        ),

        "top_geometry_candidate": (
            top_geometry_candidate
        )
    }


def group_spatial_components(
    entries,
    grouping_distance_mm=0.5
):

    buckets = {}

    for entry in entries:

        name = entry["evaluation"][
            "normalized_name"
        ]

        buckets.setdefault(
            name,
            []
        ).append(entry)

    groups = []

    for name, members in buckets.items():

        remaining = list(members)

        clusters = []

        while remaining:

            cluster = [
                remaining.pop(0)
            ]

            changed = True

            while changed:

                changed = False

                for entry in remaining[:]:

                    entry_bounds = entry["bounds"]

                    adjacent = any(
                        bounding_box_distance(
                            entry_bounds,
                            member["bounds"]
                        ) <= grouping_distance_mm
                        for member in cluster
                    )

                    if adjacent:

                        cluster.append(entry)

                        remaining.remove(entry)

                        changed = True

            clusters.append(cluster)

        clusters.sort(
            key=lambda cluster: min(
                (
                    entry["bounds"].xmin,
                    entry["bounds"].ymin,
                    entry["bounds"].zmin
                )
                for entry in cluster
            )
        )

        for index, cluster in enumerate(
            clusters,
            start=1
        ):

            group_name = (
                name
                if len(clusters) == 1
                else f"{name}__instance_{index}"
            )

            groups.append({
                "name": group_name,
                "members": cluster
            })

    return groups


def analyze_access_direction(
    group,
    pcb_bounds,
    edge_proximity_mm=1.0
):

    shape = group["shape"]

    bounds = shape.BoundingBox()

    distances = get_edge_distances(
        bounds,
        pcb_bounds
    )

    nearby_edges = [
        direction
        for direction, distance
        in distances.items()
        if distance <= edge_proximity_mm
    ]

    protruding_edges = [
        direction
        for direction, distance
        in distances.items()
        if distance < -0.01
    ]

    top_interface_hint = any(
        entry["evaluation"]["top_interface_hint"]
        for entry in group["members"]
    )

    if top_interface_hint:

        direction = None

        status = "unresolved"

        reason = (
            "possible_top_access_interface"
        )

    elif len(nearby_edges) == 1:

        direction = nearby_edges[0]

        status = "inferred_candidate"

        reason = "unique_nearby_pcb_edge"

    elif len(nearby_edges) > 1:

        direction = None

        status = "unresolved"

        reason = "multiple_nearby_pcb_edges"

    else:

        direction = None

        status = "unresolved"

        reason = "no_nearby_pcb_edge"

    return {
        "direction": direction,

        "direction_status": status,

        "direction_reason": reason,

        "edge_distances_mm": distances,

        "nearby_edges": nearby_edges,

        "protruding_edges": protruding_edges,

        "access_direction_verified": False
    }


def recognize_interfaces(
    components,
    pcb_component,
    edge_proximity_mm=1.0,
    grouping_distance_mm=0.5,
    minimum_component_size_mm=2.0
):

    pcb_shape = pcb_component["shape"]

    pcb_bounds = pcb_shape.BoundingBox()

    semantic_entries = []

    geometric_entries = []

    other_components = []

    evaluations = []

    for component in components:

        if component is pcb_component:
            continue

        evaluation = evaluate_component(
            component,
            pcb_bounds,
            edge_proximity_mm,
            minimum_component_size_mm
        )

        evaluations.append(evaluation)

        entry = {
            "component": component,

            "evaluation": evaluation,

            "bounds": (
                component["shape"].BoundingBox()
            )
        }

        classification = evaluation[
            "classification"
        ]

        if classification == "semantic_interface":

            semantic_entries.append(entry)

        elif classification == "geometric_candidate":

            geometric_entries.append(entry)

        else:

            other_components.append(evaluation)

    semantic_groups = group_spatial_components(
        semantic_entries,
        grouping_distance_mm
    )

    geometric_groups = group_spatial_components(
        geometric_entries,
        grouping_distance_mm
    )

    interface_groups = []

    candidate_groups = []

    for groups, classification, destination in [

        (
            semantic_groups,
            "semantic_interface",
            interface_groups
        ),

        (
            geometric_groups,
            "geometric_candidate",
            candidate_groups
        )

    ]:

        for group in groups:

            shapes = [
                entry["component"]["shape"]
                for entry in group["members"]
            ]

            compound = cq.Compound.makeCompound(
                shapes
            )

            group["shape"] = compound

            direction_info = analyze_access_direction(
                group,
                pcb_bounds,
                edge_proximity_mm
            )

            group["report"] = {
                "name": group["name"],

                "classification": classification,

                "component_count": len(shapes),

                "solid_count": len(
                    compound.Solids()
                ),

                "component_names": [
                    entry["component"]["name"]
                    for entry in group["members"]
                ],

                "bounds_mm": describe_bounds(
                    compound.BoundingBox()
                ),

                "geometry_valid": all(
                    shape.isValid()
                    for shape in shapes
                ),

                "interface_identity_verified": False,

                **direction_info
            }

            group["report"][
                "eligible_for_side_sweep"
            ] = (
                classification == "semantic_interface"
                and group["report"]["geometry_valid"]
                and direction_info["direction"]
                is not None
            )

            destination.append(group)

    report = {
        "pcb_name": pcb_component["name"],

        "pcb_bounds_mm": describe_bounds(
            pcb_bounds
        ),

        "total_component_count": len(components),

        "evaluated_component_count": len(
            evaluations
        ),

        "semantic_interface_component_count": len(
            semantic_entries
        ),

        "geometric_candidate_component_count": len(
            geometric_entries
        ),

        "other_component_count": len(
            other_components
        ),

        "semantic_interface_group_count": len(
            interface_groups
        ),

        "geometric_candidate_group_count": len(
            candidate_groups
        ),

        "eligible_side_sweep_count": sum(
            group["report"]["eligible_for_side_sweep"]
            for group in interface_groups
        ),

        "unresolved_semantic_interface_count": sum(
            group["report"]["direction"] is None
            for group in interface_groups
        ),

        "edge_proximity_mm": edge_proximity_mm,

        "grouping_distance_mm": grouping_distance_mm,

        "minimum_component_size_mm": (
            minimum_component_size_mm
        ),

        "semantic_interfaces": [
            group["report"]
            for group in interface_groups
        ],

        "geometric_candidates": [
            group["report"]
            for group in candidate_groups
        ],

        "other_components": other_components,

        "component_evaluations": evaluations,

        "all_interface_identities_verified": False,

        "all_access_directions_verified": False,

        "interface_recognition_complete": False
    }

    return interface_groups, candidate_groups, report


def export_groups(groups, output_path):

    if not groups:
        return False

    compound = cq.Compound.makeCompound([
        group["shape"]
        for group in groups
    ])

    cq.exporters.export(
        compound,
        str(output_path)
    )

    return True


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "device_step"
    )

    parser.add_argument(
        "--output",
        default="boolean_results"
    )

    parser.add_argument(
        "--edge-proximity",
        type=float,
        default=1.0
    )

    parser.add_argument(
        "--grouping-distance",
        type=float,
        default=0.5
    )

    parser.add_argument(
        "--minimum-component-size",
        type=float,
        default=2.0
    )

    args = parser.parse_args()

    if (
        args.edge_proximity < 0
        or args.grouping_distance < 0
        or args.minimum_component_size <= 0
    ):

        raise ValueError(
            "Invalid recognition parameters."
        )

    print(
        "Reading STEP components...",
        flush=True
    )

    components = read_named_components(
        args.device_step
    )

    print(
        f"Loaded {len(components)} components.",
        flush=True
    )

    print(
        "Recognizing PCB...",
        flush=True
    )

    pcb_component, pcb_report = recognize_pcb(
        components
    )

    if pcb_component is None:

        raise RuntimeError(
            "PCB recognition failed: "
            + pcb_report["recognition_status"]
        )

    print(
        "PCB identified:",
        pcb_component["name"],
        flush=True
    )

    print(
        "Recognizing interface candidates...",
        flush=True
    )

    interfaces, candidates, report = (
        recognize_interfaces(
            components,
            pcb_component,
            edge_proximity_mm=args.edge_proximity,
            grouping_distance_mm=args.grouping_distance,
            minimum_component_size_mm=(
                args.minimum_component_size
            )
        )
    )

    report["source_file"] = args.device_step

    report["pcb_recognition_status"] = (
        pcb_report["recognition_status"]
    )

    output = Path(args.output)

    output.mkdir(
        parents=True,
        exist_ok=True
    )

    print("\n--- Semantic Interfaces ---")

    for group in interfaces:

        info = group["report"]

        print(
            f"{info['name']}"
            f" | Components: {info['component_count']}"
            f" | Direction: {info['direction']}"
            f" | Status: {info['direction_status']}"
        )

    print("\n--- Geometric Candidates ---")

    for group in candidates:

        info = group["report"]

        print(
            f"{info['name']}"
            f" | Components: {info['component_count']}"
            f" | Nearby edges: {info['nearby_edges']}"
            f" | Direction: {info['direction']}"
        )

    print("\n--- Recognition Summary ---")

    summary_keys = [
        "total_component_count",
        "evaluated_component_count",
        "semantic_interface_component_count",
        "geometric_candidate_component_count",
        "other_component_count",
        "semantic_interface_group_count",
        "geometric_candidate_group_count",
        "eligible_side_sweep_count",
        "unresolved_semantic_interface_count",
        "interface_recognition_complete"
    ]

    for key in summary_keys:

        print(
            f"{key}: {report[key]}"
        )

    report_path = (
        output / "interface_recognition_report.json"
    )

    report_path.write_text(
        json.dumps(report, indent=4),
        encoding="utf-8"
    )

    semantic_path = (
        output / "recognized_interfaces.step"
    )

    candidate_path = (
        output / "geometric_interface_candidates.step"
    )

    if export_groups(
        interfaces,
        semantic_path
    ):

        print(
            f"\nInterfaces exported to: {semantic_path}"
        )

    if export_groups(
        candidates,
        candidate_path
    ):

        print(
            f"Candidates exported to: {candidate_path}"
        )

    print(
        f"Report exported to: {report_path}"
    )


if __name__ == "__main__":
    main()