import argparse
import json
from pathlib import Path
import cadquery as cq
from geometry.board_analysis import analyze_board
from geometry.assembly_verification import detect_collision


def enlarge_ports(step_path, output):
    root = Path(output)
    envelope = json.loads((root/'snap_fit/split/envelope/report.json').read_text())
    report = json.loads((root/'report.json').read_text())
    parts = [cq.importers.importStep(str(root/f'{n}.step')) for n in ('lower','upper')]
    board = cq.importers.importStep(str(root/'snap_fit/split/envelope/board_aligned.step'))
    components = {c['solid_index']: c['bounds_mm'] for c in analyze_board(step_path)['components']}
    d = envelope['dimensions']; shift = envelope['board_translation_mm']
    ports = []
    for p in envelope['cutouts']:
        face = p['face']; axis = face[0]; u = 'y' if axis == 'x' else 'x'; b = components[p['source_step_solid']]
        outer = d['outer_width_mm' if axis=='x' else 'outer_length_mm']/2
        inner = d['inner_width_mm' if axis=='x' else 'inner_length_mm']/2
        uc = (b[u]['min']+b[u]['max'])/2+shift['xyz'.index(u)]
        zc = (b['z']['min']+b['z']['max'])/2+shift[2]
        ports.append(dict(face=face, id=p['source_step_solid'], uc=uc, zc=zc, w=b[u]['size'], h=b['z']['size'], outer=outer, inner=inner))
    top = parts[1].val().BoundingBox().zmax; bottom = parts[0].val().BoundingBox().zmin
    for p in ports:
        # Preserve nominal 1.2 mm ligaments between rectangular openings and roof/base.
        cap = min(2., top-1.2-p['zc']-p['h']/2, p['zc']-p['h']/2-bottom-1.2)
        tangent_half = d['outer_length_mm' if p['face'][0]=='x' else 'outer_width_mm']/2
        cap = min(cap,tangent_half-1.2-abs(p['uc'])-p['w']/2)
        for q in ports:
            if q is not p and q['face']==p['face']:
                cap = min(cap,(abs(p['uc']-q['uc'])-(p['w']+q['w'])/2-1.2)/2)
        if cap < 1.-1e-6: raise ValueError(f"Insufficient ligament for port {p['id']}")
        p['outer_margin_mm'] = round(cap,6)
        p['inner_margin_mm'] = 1.
        for margin,lo,hi in [(1.,p['inner']-.01,p['outer']+.01),(cap,p['outer']-1.,p['outer']+.01)]:
            axis=p['face'][0]; sign=1 if p['face'][1]=='+' else -1
            width=p['w']+2*margin; height=p['h']+2*margin; length=hi-lo; ac=sign*(hi+lo)/2
            sizes=(length,width,height) if axis=='x' else (width,length,height)
            center=(ac,p['uc'],p['zc']) if axis=='x' else (p['uc'],ac,p['zc'])
            cutter=cq.Workplane('XY').box(*sizes).translate(center)
            parts=[part.cut(cutter) for part in parts]
    checks={n:dict(solid_count=len(part.solids().vals()),geometry_valid=len(part.solids().vals())==1 and part.val().isValid(),collision=detect_collision(part,board)) for n,part in zip(('lower','upper'),parts)}
    inter=detect_collision(*parts)
    valid=all(c['geometry_valid'] and not c['collision']['collision_detected'] for c in checks.values()) and not inter['collision_detected']
    if not valid: raise ValueError('Expanded geometry failed static checks')
    for n,part in zip(('lower','upper'),parts):
        cq.exporters.export(part,str(root/f'{n}.step'))
        printable=part if n=='lower' else part.rotate((0,0,0),(1,0,0),180)
        printable=printable.translate((0,0,-printable.val().BoundingBox().zmin))
        cq.exporters.export(printable,str(root/f'{n}_print.stl'))
    result=dict(ports=ports,nominal_ligament_target_mm=1.2,static_geometry_valid=valid,checks=checks,inter_half_collision=inter,actual_plug_access_verified=False,warnings=['Nominal rectangular ligament limits are not a global wall thickness measurement. Existing USB roof notches are retained. Actual cable dimensions and print supports remain unverified.'])
    (root/'port_clearance_report.json').write_text(json.dumps(result,indent=2))
    report.update(checks=checks,inter_half_collision=inter,static_geometry_valid=valid)
    (root/'report.json').write_text(json.dumps(report,indent=2))
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('step_path',nargs='?',default='raspberry-pi-4.step'); p.add_argument('--output',default='ventilation_results'); a=p.parse_args()
    print(json.dumps(enlarge_ports(a.step_path,a.output),indent=2))
