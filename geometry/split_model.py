import argparse
import json
from pathlib import Path

import cadquery as cq
from geometry.envelope_model import generate_envelope
from geometry.assembly_verification import detect_collision


def choose_split_height(cutouts):
    if not cutouts:
        raise ValueError('No connector openings available for horizontal split.')
    intervals = [(c['z_min'], c['z_max']) for c in cutouts]
    lo = max(a for a, b in intervals)
    hi = min(b for a, b in intervals)
    if lo < hi:
        return (lo + hi) / 2
    edges = sorted({v for pair in intervals for v in pair})
    candidates = [(a+b)/2 for a,b in zip(edges, edges[1:])]
    if not candidates:
        raise ValueError('No valid opening interval.')
    return max(candidates, key=lambda z: sum(a < z < b for a,b in intervals))


def generate_split(step_path, output='split_results', lid_thickness=2.0):
    out = Path(output)
    report = generate_envelope(step_path, str(out/'envelope'))
    if report['skipped'] or not report['geometry_valid']:
        raise ValueError('Envelope generation failed.')
    shell = cq.importers.importStep(str(out/'envelope/enclosure.step'))
    board = cq.importers.importStep(str(out/'envelope/board_aligned.step'))
    d = report['dimensions']
    w,l,h = (d[k] for k in ('outer_width_mm','outer_length_mm','outer_height_mm'))
    z = choose_split_height(report['cutouts'])
    bottom, top = -h/2, h/2
    if not bottom + 2 < z < top:
        raise ValueError('Split would intersect bottom plate or lie outside shell.')
    # Add a flat roof; the upper half is printed upside down.
    roof = cq.Workplane('XY').box(w,l,lid_thickness).translate((0,0,top+lid_thickness/2))
    closed = shell.union(roof)
    def clip(a,b):
        return closed.intersect(cq.Workplane('XY').box(w+4,l+4,b-a).translate((0,0,(a+b)/2)))
    lower = clip(bottom-1,z)
    upper = clip(z,top+lid_thickness+1)
    checks = {}
    for name, part in [('lower',lower),('upper',upper)]:
        solids = part.solids().vals()
        checks[name] = dict(solid_count=len(solids), geometry_valid=len(solids)==1 and all(s.isValid() for s in solids), collision=detect_collision(part,board))
        cq.exporters.export(part,str(out/f'{name}.step'))
        printable = part if name=='lower' else part.rotate((0,0,0),(1,0,0),180)
        printable = printable.translate((0,0,-printable.val().BoundingBox().zmin))
        cq.exporters.export(printable,str(out/f'{name}_print.stl'))
    result = dict(split_z_mm=z, split_original_step_z_mm=z-report['board_translation_mm'][2], openings_crossed=sum(c['z_min']<z<c['z_max'] for c in report['cutouts']), total_openings=len(report['cutouts']), checks=checks, inter_half_collision=detect_collision(lower,upper), snap_fit=False, warnings=['Prototype without fasteners; physical assembly and printability not verified.','Existing USB openings extended to original shell top are retained.'])
    (out/'report.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('step_path')
    p.add_argument('--output',default='split_results')
    a=p.parse_args()
    generate_split(a.step_path,a.output)
