import argparse
import json
from pathlib import Path

import cadquery as cq

from geometry.step_metadata_model import read_named_components
from geometry.pcb_recognition_model import recognize_pcb
from geometry.interface_recognition_model import recognize_interfaces


VALID_CLASSIFICATIONS = {
    "side_connector",
    "top_connector",
    "push_button",
    "internal_component",
    "unknown"
}


def load_classifications(classification_path):

    if classification_path is None:
        return {}

    with open(
        classification_path,
        encoding="utf-8"
    ) as file:

        classifications = json.load(file)

    if not isinstance(classifications, dict):

        raise ValueError(
            "Classification input must be a JSON object."
        )

    for name, classification in classifications.items():

        if classification not in VALID_CLASSIFICATIONS:

            raise ValueError(
                f"Invalid classification for {name}: "
                f"{classification}"
            )

    return classifications


def classify_interfaces(
    interface_groups,
    candidate_groups,
    classifications=None
):

    if classifications is None:
        classifications = {}

    all_groups = (
        interface_groups + candidate_groups
    )

    group_names = {
        group["name"]
        for group in all_groups
    }

    unknown_names = (
        set(classifications) - group_names
    )

    if unknown_names:

        raise ValueError(
            "Classification contains unknown groups: "
            + ", ".join(sorted(unknown_names))
        )

    classified_groups = []

    side_groups = []

    for group in all_groups:

        info = group["report"]

        name = group["name"]

        direction = info["direction"]

        if name in classifications:

            classification = classifications[name]

            classification_source = (
                "external_classification"
            )

        elif info["eligible_for_side_sweep"]:

            classification = "side_connector"

            classification_source = (
                "semantic_and_geometry_inference"
            )

        else:

            classification = "unknown"

            classification_source = (
                "unresolved"
            )

        side_sweep_eligible = (
            classification == "side_connector"
            and direction is not None
            and info["geometry_valid"]
        )

        if side_sweep_eligible:

            processing_status = (
                "ready_for_side_sweep"
            )

        elif classification == "side_connector":

            processing_status = (
                "unresolved_side_connector"
            )

        elif classification == "top_connector":

            processing_status = (
                "deferred_top_access"
            )

        elif classification == "push_button":

            processing_status = (
                "deferred_button_access"
            )

        elif classification == "internal_component":

            processing_status = (
                "assembly_sweep_only"
            )

        else:

            processing_status = "unresolved"

        classified_group = {
            **group,

            "report": {
                **info,

                "functional_classification": (
                    classification
                ),

                "classification_source": (
                    classification_source
                ),

                "processing_status": (
                    processing_status
                ),

                "eligible_for_side_sweep": (
                    side_sweep_eligible
                ),

                "functional_identity_verified": False
            }
        }

        classified_groups.append(
            classified_group
        )

        if side_sweep_eligible:

            side_groups.append(
                classified_group
            )

    report = {
        "total_group_count": len(
            classified_groups
        ),

        "external_classification_count": len(
            classifications
        ),

        "side_connector_count": sum(
            group["report"]["functional_classification"]
            == "side_connector"
            for group in classified_groups
        ),

        "top_connector_count": sum(
            group["report"]["functional_classification"]
            == "top_connector"
            for group in classified_groups
        ),

        "push_button_count": sum(
            group["report"]["functional_classification"]
            == "push_button"
            for group in classified_groups
        ),

        "internal_component_count": sum(
            group["report"]["functional_classification"]
            == "internal_component"
            for group in classified_groups
        ),

        "unknown_group_count": sum(
            group["report"]["functional_classification"]
            == "unknown"
            for group in classified_groups
        ),

        "eligible_side_sweep_count": len(
            side_groups
        ),

        "unresolved_side_connector_count": sum(
            group["report"]["processing_status"]
            == "unresolved_side_connector"
            for group in classified_groups
        ),

        "all_side_connector_geometries_valid": (
            bool(side_groups)
            and all(
                group["report"]["geometry_valid"]
                for group in side_groups
            )
        ),

        "groups": [
            group["report"]
            for group in classified_groups
        ],

        "all_functional_identities_verified": False,

        "all_access_directions_verified": False
    }

    report["side_sweep_ready"] = (
        report["eligible_side_sweep_count"] > 0
        and report["unresolved_side_connector_count"] == 0
        and report["all_side_connector_geometries_valid"]
    )

    return side_groups, classified_groups, report


def prepare_classified_interfaces(
    components,
    classification_path=None
):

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
        "Recognizing interfaces...",
        flush=True
    )

    interfaces, candidates, recognition_report = (
        recognize_interfaces(
            components,
            pcb_component
        )
    )

    classifications = load_classifications(
        classification_path
    )

    side_groups, classified_groups, report = (
        classify_interfaces(
            interfaces,
            candidates,
            classifications
        )
    )

    report["pcb_name"] = pcb_component["name"]

    report["pcb_recognition_status"] = (
        pcb_report["recognition_status"]
    )

    report["classification_file"] = (
        str(classification_path)
        if classification_path is not None
        else None
    )

    return (
        pcb_component,
        side_groups,
        classified_groups,
        report
    )


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "device_step"
    )

    parser.add_argument(
        "--classification",
        default=None
    )

    parser.add_argument(
        "--output",
        default="boolean_results"
    )

    args = parser.parse_args()

    print(
        "Reading STEP components...",
        flush=True
    )

    components = read_named_components(
        args.device_step
    )

    (
        pcb_component,
        side_groups,
        classified_groups,
        report
    ) = prepare_classified_interfaces(
        components,
        args.classification
    )

    report["source_file"] = args.device_step

    output = Path(args.output)

    output.mkdir(
        parents=True,
        exist_ok=True
    )

    report_path = (
        output / "interface_classification_report.json"
    )

    report_path.write_text(
        json.dumps(report, indent=4),
        encoding="utf-8"
    )

    print("\n--- Classified Components ---")

    for group in classified_groups:

        info = group["report"]

        print(
            f"{info['name']}"
            f" | Type: {info['functional_classification']}"
            f" | Direction: {info['direction']}"
            f" | Status: {info['processing_status']}"
        )

    print("\n--- Classification Summary ---")

    for key, value in report.items():

        if key != "groups":

            print(f"{key}: {value}")

    if not report["side_sweep_ready"]:

        raise RuntimeError(
            "Side interface classification is not ready."
        )

    compound = cq.Compound.makeCompound([
        group["shape"]
        for group in side_groups
    ])

    step_path = (
        output / "classified_side_interfaces.step"
    )

    cq.exporters.export(
        compound,
        str(step_path)
    )

    print(
        f"\nSide interfaces exported to: {step_path}"
    )

    print(
        f"Report exported to: {report_path}"
    )


if __name__ == "__main__":
    main()