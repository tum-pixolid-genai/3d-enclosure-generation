import argparse
import json
from pathlib import Path

import cadquery as cq
from geometry.board_analysis import analyze_board
from geometry.board_data import get_board_data
from geometry.cad_model import create_enclosure
from geometry.assembly_verification import detect_collision, apply_port_cutouts


def generate_envelope(step_path, output='envelope_results', clearance=1.0, wall=2.0):
    if clearance <= 0 or wall < 1.2:
        raise ValueError('Positive clearance and wall thickness >= 1.2 mm required.')
    analysis = analyze_board(step_path, clearance_mm=clearance)
    pcb = analysis['pcb_bounds_mm']
    overall = analysis['overall_bounds_mm']
    standoff = analysis['minimum_standoff_for_bottom_clearance_mm']
    inner = [overall[a]['size'] + 2 * clearance for a in 'xyz']
    dims = dict(zip(('inner_width_mm', 'inner_length_mm', 'inner_height_mm'), inner))
    dims.update(outer_width_mm=inner[0]+2*wall, outer_length_mm=inner[1]+2*wall,
                outer_height_mm=inner[2]+wall)
    shift = (-(overall['x']['min']+overall['x']['max'])/2,
             -(overall['y']['min']+overall['y']['max'])/2,
             -dims['outer_height_mm']/2+wall+standoff-pcb['z']['min'])
    data = get_board_data('raspberry_pi_4')
    mounting = dict(height_mm=standoff, diameter_mm=5.0, screw_hole_diameter_mm=2.0,
                    spacing_x_mm=data['mounting_hole_spacing_x_mm'],
                    spacing_y_mm=data['mounting_hole_spacing_y_mm'],
                    edge_offset_mm=data['mounting_hole_edge_offset_mm'],
                    board_width_mm=pcb['x']['size'], board_length_mm=pcb['y']['size'],
                    offset_x_mm=(pcb['x']['min']+pcb['x']['max'])/2+shift[0],
                    offset_y_mm=(pcb['y']['min']+pcb['y']['max'])/2+shift[1])
    shell = create_enclosure(dims, wall_thickness_mm=wall, mounting=mounting)
    board = cq.importers.importStep(str(step_path)).translate(shift)
    # Pi 4 reference connector housing solids; do not infer ports from wall collisions.
    ports = []
    for component in analysis['components']:
        if component['solid_index'] not in (42, 56, 70, 84, 94, 105, 116):
            continue
        for face in component['pcb_overhang_mm']:
            u = 'y' if face[0]=='x' else 'x'
            b = component['bounds_mm']
            offset = shift[1] if u=='y' else shift[0]
            ports.append(dict(face=face, u_min=b[u]['min']+offset-.5,
                              u_max=b[u]['max']+offset+.5,
                              z_min=b['z']['min']+shift[2]-.5,
                              z_max=b['z']['max']+shift[2]+.5,
                              source_step_solid=component['solid_index'], crosses_top_or_bottom=False))
    shell, applied, skipped = apply_port_cutouts(shell, ports, dims, wall)
    collision = detect_collision(shell, board)
    out = Path(output); out.mkdir(parents=True, exist_ok=True)
    cq.exporters.export(shell, str(out/'enclosure.step'))
    cq.exporters.export(board, str(out/'board_aligned.step'))
    report = dict(dimensions=dims, board_translation_mm=shift, mounting=mounting,
                  cutouts=applied, skipped=skipped, collision=collision,
                  geometry_valid=shell.val().isValid(), solid_count=len(shell.solids().vals()))
    (out/'report.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return report


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('step_path'); p.add_argument('--output', default='envelope_results')
    args = p.parse_args()
    generate_envelope(args.step_path, args.output)
