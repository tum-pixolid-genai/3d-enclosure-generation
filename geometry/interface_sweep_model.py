import argparse
import json
import re
from pathlib import Path

import cadquery as cq

from geometry.step_metadata_model import read_named_components
from geometry.pcb_recognition_model import find_pcb
from geometry.interface_classification_model import (
    prepare_classified_interfaces
)


DIRECTION_MAP = {
    "x_negative": "x-",
    "x_positive": "x+",
    "y_negative": "y-",
    "y_positive": "y+",
    "z_negative": "z-",
    "z_positive": "z+"
}


def identify_interface_groups(components):
    groups = {}
    unclassified = []

    for component in components:
        name = component["name"]
        lower = name.lower()

        if lower == "pcb":
            continue

        if re.search(
            r"controller|processor|memory|wireless|pmic|passive",
            lower
        ):
            continue

        if not re.search(
            r"usb|hdmi|ethernet|audio|jack|socket|"
            r"gpio|ffc|connector|displayport|"
            r"vga|dvi|rj45|header|micro.?sd|"
            r"barrel|sata|thunderbolt",
            lower
        ):
            unclassified.append(name)
            continue

        group_name = re.sub(
            r"_(shield|housing|tongue|contact|"
            r"insert|pin)(_\d+)*$",
            "",
            name,
            flags=re.IGNORECASE
        )

        groups.setdefault(group_name, []).append(
            component["shape"]
        )

    return groups, unclassified


def infer_access_direction(
    name,
    interface_bounds,
    pcb_bounds,
    proximity_mm=1.0
):
    lower = name.lower()

    if re.search(r"gpio|ffc|header", lower):
        return None, "internal_interface_requires_direction"

    distances = {
        "x-": (
            interface_bounds.xmin
            - pcb_bounds.xmin
        ),
        "x+": (
            pcb_bounds.xmax
            - interface_bounds.xmax
        ),
        "y-": (
            interface_bounds.ymin
            - pcb_bounds.ymin
        ),
        "y+": (
            pcb_bounds.ymax
            - interface_bounds.ymax
        )
    }

    candidates = {
        direction: distance
        for direction, distance in distances.items()
        if distance <= proximity_mm
    }

    if len(candidates) == 1:
        return next(iter(candidates)), "pcb_edge_candidate"

    if len(candidates) > 1:
        return None, "multiple_possible_directions"

    return None, "no_clear_access_direction"


def generate_interface_sweep(
    interface_shape,
    box,
    direction,
    clearance_mm=0.5,
    exit_margin_mm=1.0
):
    if clearance_mm < 0 or exit_margin_mm <= 0:
        raise ValueError("Invalid sweep parameters.")

    bounds = interface_shape.BoundingBox()
    box_bounds = box.val().BoundingBox()

    xmin = bounds.xmin - clearance_mm
    xmax = bounds.xmax + clearance_mm

    ymin = bounds.ymin - clearance_mm
    ymax = bounds.ymax + clearance_mm

    zmin = bounds.zmin - clearance_mm
    zmax = bounds.zmax + clearance_mm

    if direction == "x+":
        xmax = max(
            xmax,
            box_bounds.xmax + exit_margin_mm
        )

    elif direction == "x-":
        xmin = min(
            xmin,
            box_bounds.xmin - exit_margin_mm
        )

    elif direction == "y+":
        ymax = max(
            ymax,
            box_bounds.ymax + exit_margin_mm
        )

    elif direction == "y-":
        ymin = min(
            ymin,
            box_bounds.ymin - exit_margin_mm
        )

    elif direction == "z+":
        zmax = max(
            zmax,
            box_bounds.zmax + exit_margin_mm
        )

    elif direction == "z-":
        zmin = min(
            zmin,
            box_bounds.zmin - exit_margin_mm
        )

    else:
        raise ValueError(
            f"Unsupported direction: {direction}"
        )

    return cq.Solid.makeBox(
        xmax - xmin,
        ymax - ymin,
        zmax - zmin,
        cq.Vector(xmin, ymin, zmin)
    )


def describe_bounds(shape):
    bounds = shape.BoundingBox()

    return {
        "x_min": bounds.xmin,
        "x_max": bounds.xmax,
        "y_min": bounds.ymin,
        "y_max": bounds.ymax,
        "z_min": bounds.zmin,
        "z_max": bounds.zmax
    }


def verify_interface_sweep(
    interface_shape,
    cutter,
    box,
    direction
):
    source_volume = sum(
        solid.Volume()
        for solid in interface_shape.Solids()
    )

    covered_volume = sum(
        cutter.intersect(solid).Volume()
        for solid in interface_shape.Solids()
    )

    cutter_bounds = cutter.BoundingBox()
    box_bounds = box.val().BoundingBox()

    exits = {
        "x+": cutter_bounds.xmax > box_bounds.xmax,
        "x-": cutter_bounds.xmin < box_bounds.xmin,
        "y+": cutter_bounds.ymax > box_bounds.ymax,
        "y-": cutter_bounds.ymin < box_bounds.ymin,
        "z+": cutter_bounds.zmax > box_bounds.zmax,
        "z-": cutter_bounds.zmin < box_bounds.zmin
    }

    return {
        "geometry_valid": cutter.isValid(),

        "source_geometry_covered": (
            abs(source_volume - covered_volume)
            <= 0.01
        ),

        "extends_beyond_box": exits[direction],

        "source_volume_mm3": source_volume,

        "covered_volume_mm3": covered_volume,

        "cutter_volume_mm3": cutter.Volume()
    }


def get_device_translation(original, aligned):

    original_bounds = original.val().BoundingBox()
    aligned_bounds = aligned.val().BoundingBox()

    translation = (
        aligned_bounds.xmin - original_bounds.xmin,
        aligned_bounds.ymin - original_bounds.ymin,
        aligned_bounds.zmin - original_bounds.zmin
    )

    translated_original = original.val().translate(
        translation
    )

    translated_bounds = (
        translated_original.BoundingBox()
    )

    bounds_match = all(
        abs(
            getattr(translated_bounds, key)
            - getattr(aligned_bounds, key)
        ) <= 0.00001
        for key in [
            "xmin", "xmax",
            "ymin", "ymax",
            "zmin", "zmax"
        ]
    )

    if not bounds_match:

        raise RuntimeError(
            "Aligned device does not match translation."
        )

    return translation


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "device_step",
        nargs="?",
        default="raspberry-pi-4.step"
    )

    parser.add_argument(
        "--box",
        default="boolean_results/solid_box.step"
    )

    parser.add_argument(
        "--aligned-device",
        default="boolean_results/board_aligned.step"
    )

    parser.add_argument(
        "--classification",
        default=None
    )

    parser.add_argument(
        "--clearance",
        type=float,
        default=0.5
    )

    parser.add_argument(
        "--output",
        default="boolean_results"
    )

    args = parser.parse_args()

    if args.clearance < 0:

        raise ValueError(
            "Clearance must not be negative."
        )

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
        classification_report
    ) = prepare_classified_interfaces(
        components,
        args.classification
    )

    if not classification_report["side_sweep_ready"]:

        raise RuntimeError(
            "Side interface classification is not ready."
        )

    print(
        f"Side interfaces ready: {len(side_groups)}",
        flush=True
    )

    original = cq.importers.importStep(
        args.device_step
    )

    aligned = cq.importers.importStep(
        args.aligned_device
    )

    box = cq.importers.importStep(
        args.box
    )

    translation = get_device_translation(
        original,
        aligned
    )

    cutters = []

    interface_reports = []

    unresolved = []

    deferred = []

    internal_components = []

    for group in classified_groups:

        info = group["report"]

        classification = info[
            "functional_classification"
        ]

        status = info["processing_status"]

        if status == "ready_for_side_sweep":
            continue

        entry = {
            "name": group["name"],

            "classification": classification,

            "reason": status,

            "original_bounds_mm": (
                describe_bounds(group["shape"])
            )
        }

        if classification == "internal_component":

            internal_components.append(entry)

        elif classification in {
            "top_connector",
            "push_button"
        }:

            deferred.append(entry)

        else:

            unresolved.append(entry)

    print(
        "\n--- Generating Interface Sweeps ---",
        flush=True
    )

    for group in side_groups:

        info = group["report"]

        name = group["name"]

        interface = group["shape"]

        direction = DIRECTION_MAP.get(
            info["direction"]
        )

        if direction is None:

            raise RuntimeError(
                f"Unsupported direction for {name}: "
                f"{info['direction']}"
            )

        aligned_interface = interface.translate(
            translation
        )

        cutter = generate_interface_sweep(
            aligned_interface,
            box,
            direction,
            clearance_mm=args.clearance
        )

        verification = verify_interface_sweep(
            aligned_interface,
            cutter,
            box,
            direction
        )

        cutters.append(cutter)

        interface_reports.append({
            "name": name,

            "component_count": (
                info["component_count"]
            ),

            "solid_count": (
                info["solid_count"]
            ),

            "component_names": (
                info["component_names"]
            ),

            "functional_classification": (
                info["functional_classification"]
            ),

            "classification_source": (
                info["classification_source"]
            ),

            "direction": direction,

            "direction_status": (
                info["direction_status"]
            ),

            "direction_reason": (
                info["direction_reason"]
            ),

            "original_bounds_mm": (
                describe_bounds(interface)
            ),

            "aligned_bounds_mm": (
                describe_bounds(aligned_interface)
            ),

            "sweep_bounds_mm": (
                describe_bounds(cutter)
            ),

            "verification": verification
        })

        sweep_valid = all([
            verification["geometry_valid"],
            verification["source_geometry_covered"],
            verification["extends_beyond_box"]
        ])

        print(
            f"{name}: {direction} | "
            f"{'PASS' if sweep_valid else 'FAIL'}",
            flush=True
        )

    report = {
        "source_file": args.device_step,

        "classification_file": args.classification,

        "pcb_name": pcb_component["name"],

        "translation_mm": list(translation),

        "clearance_mm": args.clearance,

        "profile_method": "filled_bounding_box",

        "identified_interface_count": sum(
            group["report"]["functional_classification"]
            != "internal_component"
            for group in classified_groups
        ),

        "classified_group_count": len(
            classified_groups
        ),

        "eligible_side_sweep_count": len(
            side_groups
        ),

        "generated_sweep_count": len(cutters),

        "unresolved_interface_count": len(
            unresolved
        ),

        "deferred_interface_count": len(
            deferred
        ),

        "internal_component_count": len(
            internal_components
        ),

        "all_generated_sweeps_valid": (
            bool(cutters)
            and len(cutters) == len(side_groups)
            and all(
                item["verification"]["geometry_valid"]
                and item["verification"][
                    "source_geometry_covered"
                ]
                and item["verification"][
                    "extends_beyond_box"
                ]
                for item in interface_reports
            )
        ),

        "all_functional_identities_verified": False,

        "access_directions_verified": False,

        "all_interfaces_resolved": (
            bool(classified_groups)
            and not unresolved
            and not deferred
        ),

        "interfaces": interface_reports,

        "unresolved_interfaces": unresolved,

        "deferred_interfaces": deferred,

        "internal_components": internal_components,

        "unclassified_components": [
            item["name"]
            for item in unresolved
        ],

        "classification_summary": {
            key: value
            for key, value in classification_report.items()
            if key != "groups"
        }
    }

    output = Path(args.output)

    output.mkdir(
        parents=True,
        exist_ok=True
    )

    report_path = (
        output / "interface_sweep_report.json"
    )

    report_path.write_text(
        json.dumps(report, indent=4),
        encoding="utf-8"
    )

    print("\n--- Verification ---")

    for key, value in report.items():

        if key not in {
            "interfaces",
            "unresolved_interfaces",
            "deferred_interfaces",
            "internal_components",
            "unclassified_components",
            "classification_summary"
        }:

            print(f"{key}: {value}")

    if not report["all_generated_sweeps_valid"]:

        raise RuntimeError(
            "Interface sweep verification failed."
        )

    compound = cq.Compound.makeCompound(
        cutters
    )

    cq.exporters.export(
        compound,
        str(output / "interface_sweep.step")
    )

    print(
        "\nInterface sweep exported successfully."
    )

    print(
        f"STEP: {output / 'interface_sweep.step'}"
    )

    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()