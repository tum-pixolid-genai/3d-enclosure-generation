import argparse
import json
import random
from pathlib import Path

import cadquery as cq

from geometry.step_metadata_model import read_named_components


def get_assembly_bounds(components):

    compound = cq.Compound.makeCompound([
        component["shape"]
        for component in components
    ])

    return compound.BoundingBox()


def get_horizontal_face_area(shape):

    areas = []

    for face in shape.Faces():

        if face.geomType() != "PLANE":
            continue

        normal = face.normalAt()

        if abs(normal.z) >= 0.99:
            areas.append(face.Area())

    return max(areas, default=0.0)


def calculate_component_support(
    candidate,
    components,
    surface_distance_mm=2.0
):

    bounds = candidate["shape"].BoundingBox()

    supported_count = 0

    other_count = 0

    for component in components:

        if component is candidate:
            continue

        other_count += 1

        other = component["shape"].BoundingBox()

        overlap_x = max(
            0.0,
            min(bounds.xmax, other.xmax)
            - max(bounds.xmin, other.xmin)
        )

        overlap_y = max(
            0.0,
            min(bounds.ymax, other.ymax)
            - max(bounds.ymin, other.ymin)
        )

        other_area = other.xlen * other.ylen

        if other_area <= 1e-8:
            continue

        overlap_ratio = (
            overlap_x * overlap_y
            / other_area
        )

        if overlap_ratio < 0.5:
            continue

        distance_above = abs(
            other.zmin - bounds.zmax
        )

        distance_below = abs(
            other.zmax - bounds.zmin
        )

        near_surface = (
            min(distance_above, distance_below)
            <= surface_distance_mm
        )

        crosses_board_height = (
            other.zmin <= bounds.zmax
            and other.zmax >= bounds.zmin
        )

        if near_surface or crosses_board_height:
            supported_count += 1

    support_ratio = (
        supported_count / other_count
        if other_count > 0
        else 0.0
    )

    return supported_count, support_ratio


def has_pcb_name(name):

    normalized = (
        name.lower()
        .replace("-", "_")
        .replace(" ", "_")
    )

    return normalized in {
        "pcb",
        "printed_circuit_board",
        "circuit_board",
        "printed_wiring_board",
        "pwb"
    }


def evaluate_pcb_candidate(
    component,
    components,
    assembly_bounds,
    use_names=True
):

    shape = component["shape"]

    bounds = shape.BoundingBox()

    xy_area = bounds.xlen * bounds.ylen

    assembly_xy_area = (
        assembly_bounds.xlen
        * assembly_bounds.ylen
    )

    minimum_horizontal_length = min(
        bounds.xlen,
        bounds.ylen
    )

    if (
        xy_area <= 1e-8
        or assembly_xy_area <= 1e-8
        or minimum_horizontal_length <= 1e-8
        or bounds.zlen <= 1e-8
    ):
        return None

    area_ratio = (
        xy_area / assembly_xy_area
    )

    thickness_ratio = (
        bounds.zlen
        / minimum_horizontal_length
    )

    horizontal_face_area = (
        get_horizontal_face_area(shape)
    )

    planar_area_ratio = (
        horizontal_face_area / xy_area
    )

    bounding_volume = (
        xy_area * bounds.zlen
    )

    material_ratio = (
        shape.Volume() / bounding_volume
    )

    supported_count, support_ratio = (
        calculate_component_support(
            component,
            components
        )
    )

    name_match = (
        has_pcb_name(component["name"])
        if use_names
        else False
    )

    checks = {
        "single_solid": (
            len(shape.Solids()) == 1
        ),

        "geometry_valid": (
            shape.isValid()
        ),

        "large_relative_area": (
            area_ratio >= 0.35
        ),

        "thin_plate_geometry": (
            thickness_ratio <= 0.15
        ),

        "large_horizontal_face": (
            planar_area_ratio >= 0.5
        ),

        "sufficient_material": (
            material_ratio >= 0.5
        ),

        "component_support_evidence": (
            supported_count >= 2
            and support_ratio >= 0.1
        )
    }

    geometry_candidate = all(
        checks.values()
    )

    flatness_score = max(
        0.0,
        1.0 - thickness_ratio / 0.15
    )

    geometry_score = (
        0.35 * min(area_ratio, 1.0)
        + 0.20 * flatness_score
        + 0.20 * min(planar_area_ratio, 1.0)
        + 0.10 * min(material_ratio, 1.0)
        + 0.15 * support_ratio
    )

    semantic_bonus = (
        0.05 if name_match else 0.0
    )

    score = (
        geometry_score + semantic_bonus
    )

    return {
        "name": component["name"],

        "solid_count": len(shape.Solids()),

        "bounds_mm": {
            "x_min": bounds.xmin,
            "x_max": bounds.xmax,
            "y_min": bounds.ymin,
            "y_max": bounds.ymax,
            "z_min": bounds.zmin,
            "z_max": bounds.zmax,

            "x_length": bounds.xlen,
            "y_length": bounds.ylen,
            "z_length": bounds.zlen
        },

        "xy_area_mm2": xy_area,

        "relative_xy_area": area_ratio,

        "thickness_ratio": thickness_ratio,

        "largest_horizontal_face_mm2": (
            horizontal_face_area
        ),

        "planar_area_ratio": planar_area_ratio,

        "material_ratio": material_ratio,

        "supported_component_count": (
            supported_count
        ),

        "supported_component_ratio": (
            support_ratio
        ),

        "semantic_name_match": name_match,

        "geometry_checks": checks,

        "geometry_candidate": (
            geometry_candidate
        ),

        "geometry_score": geometry_score,

        "semantic_bonus": semantic_bonus,

        "recognition_score": score
    }


def recognize_pcb(
    components,
    use_names=True,
    ambiguity_margin=0.08
):

    if not components:
        raise ValueError(
            "No STEP components available."
        )

    assembly_bounds = get_assembly_bounds(
        components
    )

    evaluations = []

    candidates = []

    for component in components:

        evaluation = evaluate_pcb_candidate(
            component,
            components,
            assembly_bounds,
            use_names=use_names
        )

        if evaluation is None:
            continue

        evaluations.append(evaluation)

        if evaluation["geometry_candidate"]:

            candidates.append({
                "component": component,
                "evaluation": evaluation
            })

    candidates.sort(
        key=lambda item: (
            item["evaluation"]["recognition_score"]
        ),
        reverse=True
    )

    report = {
        "component_count": len(components),

        "evaluated_component_count": (
            len(evaluations)
        ),

        "geometry_candidate_count": (
            len(candidates)
        ),

        "semantic_recognition_enabled": (
            use_names
        ),

        "ambiguity_margin": ambiguity_margin,

        "recognition_status": "unresolved",

        "pcb_identified": False,

        "selected_pcb": None,

        "score_difference": None,

        "candidates": [
            item["evaluation"]
            for item in candidates
        ],

        "component_evaluations": evaluations,

        "physical_pcb_identity_verified": False
    }

    if not candidates:

        report["recognition_status"] = (
            "no_valid_candidate"
        )

        return None, report

    best = candidates[0]

    if len(candidates) > 1:

        best_score = (
            best["evaluation"]["recognition_score"]
        )

        second_score = (
            candidates[1]["evaluation"][
                "recognition_score"
            ]
        )

        score_difference = (
            best_score - second_score
        )

        report["score_difference"] = (
            score_difference
        )

        if score_difference < ambiguity_margin:

            report["recognition_status"] = (
                "ambiguous_candidates"
            )

            return None, report

    report["recognition_status"] = (
        "unique_candidate"
        if len(candidates) == 1
        else "highest_scoring_candidate"
    )

    report["pcb_identified"] = True

    report["selected_pcb"] = (
        best["evaluation"]
    )

    return best["component"], report


def find_pcb(components):

    component, report = recognize_pcb(
        components
    )

    if component is None:

        raise RuntimeError(
            "PCB recognition failed: "
            + report["recognition_status"]
        )

    return component["shape"]


def same_geometry(
    first,
    second,
    tolerance_mm=0.001
):

    if first is None or second is None:
        return False

    first_shape = first["shape"]

    second_shape = second["shape"]

    first_bounds = first_shape.BoundingBox()

    second_bounds = second_shape.BoundingBox()

    first_values = [
        first_bounds.xmin,
        first_bounds.xmax,
        first_bounds.ymin,
        first_bounds.ymax,
        first_bounds.zmin,
        first_bounds.zmax
    ]

    second_values = [
        second_bounds.xmin,
        second_bounds.xmax,
        second_bounds.ymin,
        second_bounds.ymax,
        second_bounds.zmin,
        second_bounds.zmax
    ]

    bounds_match = all(
        abs(a - b) <= tolerance_mm
        for a, b in zip(
            first_values,
            second_values
        )
    )

    first_volume = first_shape.Volume()

    second_volume = second_shape.Volume()

    common_volume = (
        first_shape.intersect(
            second_shape
        ).Volume()
    )

    volume_tolerance = max(
        0.001,
        first_volume * 1e-6
    )

    volume_match = (
        abs(first_volume - second_volume)
        <= volume_tolerance
    )

    overlap_match = (
        abs(first_volume - common_volume)
        <= volume_tolerance
        and abs(second_volume - common_volume)
        <= volume_tolerance
    )

    return (
        bounds_match
        and volume_match
        and overlap_match
    )


def verify_ambiguity_handling(
    selected_component
):

    duplicate = {
        "name": selected_component["name"],
        "shape": selected_component["shape"]
    }

    bounds = (
        selected_component["shape"].BoundingBox()
    )

    component_size = min(
        bounds.xlen,
        bounds.ylen
    ) * 0.05

    test_components = [
        selected_component,
        duplicate
    ]

    for fraction in [0.25, 0.75]:

        test_shape = cq.Solid.makeBox(
            component_size,
            component_size,
            component_size,
            cq.Vector(
                bounds.xmin
                + bounds.xlen * fraction,

                bounds.ymin
                + bounds.ylen * fraction,

                bounds.zmax
            )
        )

        test_components.append({
            "name": "synthetic_test_component",
            "shape": test_shape
        })

    result, report = recognize_pcb(
        test_components,
        use_names=False
    )

    return {
        "test_type": (
            "synthetic_duplicate_pcb_candidates"
        ),

        "candidate_count": (
            report["geometry_candidate_count"]
        ),

        "recognition_status": (
            report["recognition_status"]
        ),

        "ambiguity_correctly_rejected": (
            result is None
            and report["recognition_status"]
            == "ambiguous_candidates"
        )
    }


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
        "--ignore-names",
        action="store_true"
    )

    parser.add_argument(
        "--shuffle",
        action="store_true"
    )

    args = parser.parse_args()

    components = read_named_components(
        args.device_step
    )

    if args.shuffle:

        random.Random(42).shuffle(
            components
        )

    selected, report = recognize_pcb(
        components,
        use_names=not args.ignore_names
    )

    report["source_file"] = args.device_step

    report["component_order_shuffled"] = (
        args.shuffle
    )

    output = Path(args.output)

    output.mkdir(
        parents=True,
        exist_ok=True
    )

    report_path = (
        output / "pcb_recognition_report.json"
    )

    if selected is None:

        report["recognition_tests_passed"] = False

        report_path.write_text(
            json.dumps(report, indent=4),
            encoding="utf-8"
        )

        print(
            "PCB recognition failed:",
            report["recognition_status"]
        )

        print(
            "Candidate count:",
            report["geometry_candidate_count"]
        )

        print(f"Report: {report_path}")

        raise RuntimeError(
            "A reliable PCB candidate "
            "could not be identified."
        )

    geometry_only, geometry_report = (
        recognize_pcb(
            components,
            use_names=False
        )
    )

    shuffled_components = list(
        components
    )

    random.Random(123).shuffle(
        shuffled_components
    )

    shuffled_result, shuffled_report = (
        recognize_pcb(
            shuffled_components,
            use_names=not args.ignore_names
        )
    )

    geometry_only_matches = same_geometry(
        selected,
        geometry_only
    )

    shuffled_result_matches = same_geometry(
        selected,
        shuffled_result
    )

    ambiguity_test = verify_ambiguity_handling(
        selected
    )

    report["generalization_tests"] = {
        "geometry_only_recognition": (
            geometry_report["pcb_identified"]
        ),

        "geometry_only_matches": (
            geometry_only_matches
        ),

        "shuffled_recognition": (
            shuffled_report["pcb_identified"]
        ),

        "shuffled_result_matches": (
            shuffled_result_matches
        ),

        "ambiguity_test": ambiguity_test
    }

    report["recognition_tests_passed"] = all([
        report["pcb_identified"],
        geometry_only_matches,
        shuffled_result_matches,
        ambiguity_test[
            "ambiguity_correctly_rejected"
        ]
    ])

    report_path.write_text(
        json.dumps(report, indent=4),
        encoding="utf-8"
    )

    print("\n--- PCB Recognition ---")

    print(
        json.dumps(
            report["selected_pcb"],
            indent=4
        )
    )

    print("\n--- Generalization Tests ---")

    print(
        json.dumps(
            report["generalization_tests"],
            indent=4
        )
    )

    print("\n--- Verification ---")

    print(
        "Component count:",
        report["component_count"]
    )

    print(
        "PCB candidate count:",
        report["geometry_candidate_count"]
    )

    print(
        "Recognition status:",
        report["recognition_status"]
    )

    print(
        "PCB identified:",
        report["pcb_identified"]
    )

    print(
        "Recognition tests passed:",
        report["recognition_tests_passed"]
    )

    print(
        "Physical PCB identity verified:",
        report["physical_pcb_identity_verified"]
    )

    if not report["recognition_tests_passed"]:

        raise RuntimeError(
            "PCB recognition generalization "
            "tests failed. Check the report."
        )

    pcb_path = (
        output / "recognized_pcb.step"
    )

    cq.exporters.export(
        selected["shape"],
        str(pcb_path)
    )

    print(f"\nPCB exported to: {pcb_path}")

    print(f"Report exported to: {report_path}")


if __name__ == "__main__":
    main()