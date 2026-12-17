import argparse
import json
from pathlib import Path

import cadquery as cq


def bounds(solids):
    boxes = [solid.BoundingBox() for solid in solids]
    result = {}
    for axis in 'xyz':
        low = min(getattr(box, axis + 'min') for box in boxes)
        high = max(getattr(box, axis + 'max') for box in boxes)
        result[axis] = {'min': round(low, 6), 'max': round(high, 6),
                        'size': round(high - low, 6)}
    return result


def analyze_board(step_path, pcb_index=0, clearance_mm=1.0):
    if clearance_mm < 0:
        raise ValueError('Clearance must be nonnegative.')
    solids = cq.importers.importStep(str(step_path)).solids().vals()
    if not solids or not 0 <= pcb_index < len(solids):
        raise ValueError('Invalid PCB solid index.')
    pcb = bounds([solids[pcb_index]])
    overall = bounds(solids)
    components = []
    for index, solid in enumerate(solids):
        if index == pcb_index:
            continue
        box = bounds([solid])
        overhang = {}
        for axis in 'xy':
            for side, value in [('-', pcb[axis]['min'] - box[axis]['min']),
                                ('+', box[axis]['max'] - pcb[axis]['max'])]:
                if value > 1e-5:
                    overhang[axis + side] = round(value, 6)
        components.append({'solid_index': index, 'bounds_mm': box,
                           'pcb_overhang_mm': overhang})
    return {'step_file': Path(step_path).name, 'solid_count': len(solids),
            'pcb_solid_index': pcb_index, 'pcb_bounds_mm': pcb,
            'overall_bounds_mm': overall, 'components': components,
            'clearance_mm': clearance_mm,
            'envelope_inner_xy_mm': {a: round(overall[a]['size'] + 2 * clearance_mm, 6) for a in 'xy'},
            'pcb_centered_inner_xy_mm': {a: round(2 * (max(overall[a]['max'] - (pcb[a]['min'] + pcb[a]['max']) / 2, (pcb[a]['min'] + pcb[a]['max']) / 2 - overall[a]['min']) + clearance_mm), 6) for a in 'xy'},
            'minimum_standoff_for_bottom_clearance_mm': round(max(0, pcb['z']['min'] - overall['z']['min']) + clearance_mm, 6)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('step_path')
    parser.add_argument('--pcb-index', type=int, default=0)
    parser.add_argument('--clearance', type=float, default=1.0)
    parser.add_argument('--output', default='board_analysis.json')
    args = parser.parse_args()
    report = analyze_board(args.step_path, args.pcb_index, args.clearance)
    Path(args.output).write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'components'}, indent=2))


if __name__ == '__main__':
    main()
