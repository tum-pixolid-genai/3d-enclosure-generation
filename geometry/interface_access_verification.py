import argparse
import json
from pathlib import Path

import cadquery as cq

from geometry.step_metadata_model import (
    read_named_components
)

from geometry.interface_sweep_model import (
    generate_interface_sweep,
    describe_bounds,
    DIRECTION_MAP
)

from geometry.interface_classification_model import (
    prepare_classified_interfaces
)


def generate_access_path(
    interface,
    box,
    direction,
    clearance_mm=0.5
):
    cutter = generate_interface_sweep(
        interface,
        box,
        direction,
        clearance_mm=clearance_mm
    )

    source = interface.BoundingBox()
    sweep = cutter.BoundingBox()

    xmin = sweep.xmin
    xmax = sweep.xmax
    ymin = sweep.ymin
    ymax = sweep.ymax
    zmin = sweep.zmin
    zmax = sweep.zmax

    if direction == "x+":
        xmin = source.xmax

    elif direction == "x-":
        xmax = source.xmin

    elif direction == "y+":
        ymin = source.ymax

    elif direction == "y-":
        ymax = source.ymin

    elif direction == "z+":
        zmin = source.zmax

    elif direction == "z-":
        zmax = source.zmin

    else:
        raise ValueError(
            f"Unsupported direction: {direction}"
        )

    dimensions = (
        xmax - xmin,
        ymax - ymin,
        zmax - zmin
    )

    if min(dimensions) <= 0:
        raise RuntimeError(
            "Access path has invalid dimensions."
        )

    return cq.Solid.makeBox(
        dimensions[0],
        dimensions[1],
        dimensions[2],
        cq.Vector(xmin, ymin, zmin)
    )


def bounding_boxes_overlap(shape_a, shape_b):
    a = shape_a.BoundingBox()
    b = shape_b.BoundingBox()

    return (
        a.xmin < b.xmax
        and a.xmax > b.xmin
        and a.ymin < b.ymax
        and a.ymax > b.ymin
        and a.zmin < b.zmax
        and a.zmax > b.zmin
    )


def verify_access_path(
    access_path,
    components,
    excluded_shapes,
    tolerance_mm3=0.01
):
    collisions = []
    total_collision = 0.0

    excluded_ids = {
        id(shape)
        for shape in excluded_shapes
    }

    for component in components:

        if id(component["original_shape"]) in excluded_ids:
            continue

        shape = component["aligned_shape"]

        if not bounding_boxes_overlap(
            access_path,
            shape
        ):
            continue

        collision_volume = sum(
            access_path.intersect(solid).Volume()
            for solid in shape.Solids()
        )

        total_collision += collision_volume

        if collision_volume > tolerance_mm3:

            collisions.append({
                "component": component["name"],
                "collision_volume_mm3": collision_volume
            })

    return {
        "access_path_valid": access_path.isValid(),

        "access_path_volume_mm3": (
            access_path.Volume()
        ),

        "total_collision_volume_mm3": (
            total_collision
        ),

        "blocking_component_count": len(
            collisions
        ),

        "blocking_components": collisions,

        "access_path_clear": (
            access_path.isValid()
            and total_collision <= tolerance_mm3
        )
    }


def verify_group_consistency(
    group,
    interface_info,
    translation,
    tolerance_mm=0.0001
):

    info = group["report"]

    direction = DIRECTION_MAP.get(
        info["direction"]
    )

    if direction != interface_info["direction"]:

        raise RuntimeError(
            f"Interface direction mismatch: "
            f"{group['name']}"
        )

    if (
        info["component_count"]
        != interface_info["component_count"]
    ):

        raise RuntimeError(
            f"Interface component count mismatch: "
            f"{group['name']}"
        )

    if "component_names" in interface_info:

        if sorted(info["component_names"]) != sorted(
            interface_info["component_names"]
        ):

            raise RuntimeError(
                f"Interface component names mismatch: "
                f"{group['name']}"
            )

    interface = group["shape"].translate(
        translation
    )

    actual_bounds = describe_bounds(
        interface
    )

    expected_bounds = interface_info[
        "aligned_bounds_mm"
    ]

    bounds_match = all(
        abs(
            actual_bounds[key]
            - expected_bounds[key]
        ) <= tolerance_mm
        for key in expected_bounds
    )

    if not bounds_match:

        raise RuntimeError(
            f"Interface geometry bounds mismatch: "
            f"{group['name']}"
        )

    return interface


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
        "--sweep-report",
        default=(
            "boolean_results/"
            "interface_sweep_report.json"
        )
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

    sweep_report = json.loads(
        Path(args.sweep_report).read_text(
            encoding="utf-8"
        )
    )

    if not sweep_report.get(
        "all_generated_sweeps_valid",
        False
    ):

        raise RuntimeError(
            "Interface sweep verification has not passed."
        )

    if Path(
        sweep_report["source_file"]
    ).resolve() != Path(
        args.device_step
    ).resolve():

        raise RuntimeError(
            "Sweep report belongs to a different device."
        )

    translation = tuple(
        sweep_report["translation_mm"]
    )

    clearance = sweep_report["clearance_mm"]

    classification_path = (
        args.classification
        if args.classification is not None
        else sweep_report.get("classification_file")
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
        classification_path
    )

    if not classification_report["side_sweep_ready"]:

        raise RuntimeError(
            "Side interface classification is not ready."
        )

    groups = {
        group["name"]: group
        for group in side_groups
    }

    expected_names = {
        item["name"]
        for item in sweep_report["interfaces"]
    }

    actual_names = set(groups)

    if expected_names != actual_names:

        raise RuntimeError(
            "Interface groups do not match sweep report."
        )

    if len(expected_names) != len(
        sweep_report["interfaces"]
    ):

        raise RuntimeError(
            "Duplicate interface names in sweep report."
        )

    print(
        f"Interface groups matched: {len(groups)}",
        flush=True
    )

    box = cq.importers.importStep(
        args.box
    )

    aligned_components = [
        {
            "name": component["name"],

            "original_shape": component["shape"],

            "aligned_shape": (
                component["shape"].translate(
                    translation
                )
            )
        }
        for component in components
    ]

    results = []
    access_paths = []

    print(
        "\n--- Interface Access Verification ---",
        flush=True
    )

    for interface_info in sweep_report["interfaces"]:

        name = interface_info["name"]

        direction = interface_info["direction"]

        group = groups[name]

        source_shapes = [
            entry["component"]["shape"]
            for entry in group["members"]
        ]

        interface = verify_group_consistency(
            group,
            interface_info,
            translation
        )

        access_path = generate_access_path(
            interface,
            box,
            direction,
            clearance_mm=clearance
        )

        verification = verify_access_path(
            access_path,
            aligned_components,
            source_shapes
        )

        access_paths.append(
            access_path
        )

        results.append({
            "name": name,

            "direction": direction,

            "component_count": len(
                source_shapes
            ),

            "functional_classification": (
                group["report"][
                    "functional_classification"
                ]
            ),

            "classification_source": (
                group["report"][
                    "classification_source"
                ]
            ),

            "sweep_group_consistent": True,

            "access_path_bounds_mm": (
                describe_bounds(access_path)
            ),

            **verification
        })

        status = (
            "PASS"
            if verification["access_path_clear"]
            else "FAIL"
        )

        print(
            f"{name}: {direction} | "
            f"{status} | "
            f"collision = "
            f"{verification['total_collision_volume_mm3']:.6f} mm3",
            flush=True
        )

        for collision in verification[
            "blocking_components"
        ]:

            print(
                f"  Blocking component: "
                f"{collision['component']} | "
                f"{collision['collision_volume_mm3']:.6f} mm3"
            )

    passed = sum(
        item["access_path_clear"]
        for item in results
    )

    report = {
        "source_file": args.device_step,

        "classification_file": classification_path,

        "source_sweep_report": args.sweep_report,

        "pcb_name": pcb_component["name"],

        "translation_mm": list(translation),

        "clearance_mm": clearance,

        "collision_tolerance_mm3": 0.01,

        "interface_groups_match": True,

        "all_sweep_groups_consistent": (
            bool(results)
            and all(
                item["sweep_group_consistent"]
                for item in results
            )
        ),

        "tested_interface_count": len(results),

        "passed_interface_count": passed,

        "failed_interface_count": (
            len(results) - passed
        ),

        "all_tested_access_paths_clear": (
            bool(results)
            and passed == len(results)
        ),

        "unresolved_interfaces": (
            sweep_report["unresolved_interfaces"]
        ),

        "deferred_interfaces": (
            sweep_report.get(
                "deferred_interfaces",
                []
            )
        ),

        "actual_plug_fit_verified": False,

        "access_directions_verified": False,

        "interfaces": results
    }

    output = Path(args.output)

    output.mkdir(
        parents=True,
        exist_ok=True
    )

    report_path = (
        output / "interface_access_report.json"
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
            "deferred_interfaces"
        }:

            print(f"{key}: {value}")

    print(
        f"\nReport exported to: {report_path}"
    )

    if not report["all_tested_access_paths_clear"]:

        print(
            "\nWARNING: Access path collision detected. "
            "Physical connector accessibility requires review. "
            "Continuing for geometry testing only."
        )

    compound = cq.Compound.makeCompound(
        access_paths
    )

    step_path = (
        output / "interface_access_paths.step"
    )

    cq.exporters.export(
        compound,
        str(step_path)
    )

    print(
        f"Access paths exported to: {step_path}"
    )


if __name__ == "__main__":
    main()