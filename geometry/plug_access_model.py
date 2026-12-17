import argparse
import json
from pathlib import Path
import cadquery as cq
from geometry.board_analysis import analyze_board

def verify_ports(parts, analysis, envelope):
    components = {c['solid_index']: c['bounds_mm'] for c in analysis['components']}
    shift = envelope['board_translation_mm']
    dims = envelope['dimensions']
    results = []
    for port in envelope['cutouts']:
        face = port['face']
        axis = face[0]
        u = 'y' if axis == 'x' else 'x'
        sign = 1 if face[1] == '+' else -1
        b = components[port['source_step_solid']]
        outer = dims['outer_width_mm' if axis == 'x' else 'outer_length_mm']/2
        front = b[axis]['max' if sign == 1 else 'min'] + shift['xyz'.index(axis)]
        depth = outer-sign*front
        center_u = (b[u]['min']+b[u]['max'])/2+shift['xyz'.index(u)]
        center_z = (b['z']['min']+b['z']['max'])/2+shift[2]
        cases = []
        # Straight swept rectangular access gauges, not actual cable models.
        for margin in (0, 0.5, 1.0, 2.0):
            width = b[u]['size']+2*margin
            height = b['z']['size']+2*margin
            length = depth+5
            center_axis = front+sign*length/2
            sizes = (length,width,height) if axis=='x' else (width,length,height)
            center = (center_axis,center_u,center_z) if axis=='x' else (center_u,center_axis,center_z)
            gauge = cq.Workplane('XY').box(*sizes).translate(center).val()
            volume = sum(s.Volume() for part in parts for s in part.val().intersect(gauge).Solids())
            cases.append(dict(extra_margin_per_side_mm=margin,intersection_mm3=round(volume,6),clear=volume<=0.01))
        results.append(dict(source_step_solid=port['source_step_solid'],face=face,recess_mm=round(depth,6),gauges=cases))
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('step_path', nargs='?', default='raspberry-pi-4.step')
    parser.add_argument('--results', default='ventilation_results')
    args = parser.parse_args()
    root = Path(args.results)
    envelope = json.loads((root/'snap_fit/split/envelope/report.json').read_text())
    parts = [cq.importers.importStep(str(root/f'{name}.step')) for name in ('lower','upper')]
    result = verify_ports(parts, analyze_board(args.step_path), envelope)
    (root/'plug_access_report.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))

if __name__ == '__main__':
    main()
