import argparse
import json
from pathlib import Path

import cadquery as cq

from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.XCAFDoc import XCAFDoc_DocumentTool
from OCP.TDataStd import TDataStd_Name
from OCP.TDocStd import TDocStd_Document
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDF import TDF_Label, TDF_LabelSequence
from OCP.TopLoc import TopLoc_Location
from OCP.IFSelect import IFSelect_RetDone


def get_label_name(label):
    attribute = TDataStd_Name()

    if label.FindAttribute(
        TDataStd_Name.GetID_s(),
        attribute
    ):
        return attribute.Get().ToExtString()

    return ""


def read_named_components(step_path):
    document = TDocStd_Document(
        TCollection_ExtendedString("STEP")
    )

    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)

    status = reader.ReadFile(str(step_path))

    if status != IFSelect_RetDone:
        raise RuntimeError("Failed to read STEP file.")

    if not reader.Transfer(document):
        raise RuntimeError("Failed to transfer STEP document.")

    shape_tool = XCAFDoc_DocumentTool.ShapeTool_s(
        document.Main()
    )

    components = []

    def walk(label, parent_location):
        location = parent_location
        target = label

        if shape_tool.IsReference_s(label):
            referred = TDF_Label()

            if not shape_tool.GetReferredShape_s(
                label,
                referred
            ):
                raise RuntimeError(
                    "Failed to resolve STEP reference."
                )

            location = parent_location.Multiplied(
                shape_tool.GetLocation_s(label)
            )

            target = referred

        name = (
            get_label_name(target)
            or get_label_name(label)
            or "Unnamed"
        )

        if shape_tool.IsAssembly_s(target):
            children = TDF_LabelSequence()

            shape_tool.GetComponents_s(
                target,
                children,
                False
            )

            for index in range(
                1,
                children.Length() + 1
            ):
                walk(
                    children.Value(index),
                    location
                )

        else:
            raw_shape = shape_tool.GetShape_s(target)

            if raw_shape.IsNull():
                return

            located_shape = raw_shape.Moved(location)

            shape = cq.Shape.cast(located_shape)

            if not shape.Solids():
                return

            components.append({
                "name": name,
                "shape": shape
            })

    roots = TDF_LabelSequence()

    shape_tool.GetFreeShapes(roots)

    for index in range(1, roots.Length() + 1):
        walk(
            roots.Value(index),
            TopLoc_Location()
        )

    return components


def describe_component(component):
    shape = component["shape"]
    bounds = shape.BoundingBox()

    return {
        "name": component["name"],
        "solid_count": len(shape.Solids()),
        "geometry_valid": shape.isValid(),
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
        }
    }


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("device_step")

    parser.add_argument(
        "--output",
        default="boolean_results"
    )

    args = parser.parse_args()

    components = read_named_components(
        args.device_step
    )

    if not components:
        raise RuntimeError(
            "No named solid components found."
        )

    descriptions = [
        describe_component(component)
        for component in components
    ]

    original = cq.importers.importStep(
        args.device_step
    )

    original_solids = original.solids().size()

    extracted_solids = sum(
        item["solid_count"]
        for item in descriptions
    )

    compound = cq.Compound.makeCompound([
        component["shape"]
        for component in components
    ])

    original_bounds = original.val().BoundingBox()
    extracted_bounds = compound.BoundingBox()

    bounds_match = all(
        abs(
            getattr(original_bounds, key)
            - getattr(extracted_bounds, key)
        ) < 0.000001
        for key in [
            "xmin", "xmax",
            "ymin", "ymax",
            "zmin", "zmax"
        ]
    )

    report = {
        "source_file": args.device_step,
        "component_count": len(components),
        "original_solid_count": original_solids,
        "extracted_solid_count": extracted_solids,
        "solid_count_matches": (
            original_solids == extracted_solids
        ),
        "overall_bounds_match": bounds_match,
        "all_components_valid": all(
            item["geometry_valid"]
            for item in descriptions
        ),
        "components": descriptions
    }

    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)

    report_file = output / "step_metadata_report.json"

    report_file.write_text(
        json.dumps(report, indent=4),
        encoding="utf-8"
    )

    for item in descriptions:
        print(
            f"{item['name']}: "
            f"{item['solid_count']} solid(s)"
        )

    print("\n--- Verification ---")

    for key, value in report.items():
        if key != "components":
            print(f"{key}: {value}")

    print(f"\nReport exported to: {report_file}")

    if not (
        report["solid_count_matches"]
        and report["overall_bounds_match"]
        and report["all_components_valid"]
    ):
        raise RuntimeError(
            "STEP metadata verification failed."
        )


if __name__ == "__main__":
    main()