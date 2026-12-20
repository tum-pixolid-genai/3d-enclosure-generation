import argparse
import json
from pathlib import Path
import cadquery as cq
from geometry.snap_fit_model import generate_snap_fit
from geometry.assembly_verification import detect_collision


def generate_ventilation(step_path, output='ventilation_results', enabled=True, joint_style='external'):
    out = Path(output)
    base = out / 'snap_fit'
    snap = generate_snap_fit(step_path, str(base), joint_style=joint_style)
    lower = cq.importers.importStep(str(base/'lower.step'))
    upper = cq.importers.importStep(str(base/'upper.step'))
    board = cq.importers.importStep(str(base/'split/envelope/board_aligned.step'))
    envelope = json.loads((base/'split/envelope/report.json').read_text())
    d = envelope['dimensions']
    roof_z = d['outer_height_mm']/2
    top = upper.val().BoundingBox().zmax
    width, length, pitch = 3.0, 30.0, 6.0
    slots = []
    if enabled:
        if d['outer_width_mm'] < 55 or d['outer_length_mm'] < 42:
            raise ValueError('Roof too small for prototype ventilation pattern.')
        for i in range(-4, 5):
            x = i*pitch
            cutter = cq.Workplane('XY').box(width,length,top-roof_z+0.2).translate((x,0,(top+roof_z)/2))
            before = upper.val().Volume()
            upper = upper.cut(cutter)
            removed = before-upper.val().Volume()
            expected = width*length*(top-roof_z)
            if abs(removed-expected) > 0.01:
                raise ValueError('Ventilation slot does not cross a complete roof region.')
            slots.append(dict(x_mm=x,y_mm=0,width_mm=width,length_mm=length,removed_volume_mm3=round(removed,6)))
    checks = {}
    for name,part in [('lower',lower),('upper',upper)]:
        solids = part.solids().vals()
        checks[name] = dict(solid_count=len(solids),geometry_valid=len(solids)==1 and all(s.isValid() for s in solids),collision=detect_collision(part,board))
    inter = detect_collision(lower,upper)
    valid = all(c['geometry_valid'] and not c['collision']['collision_detected'] for c in checks.values()) and not inter['collision_detected']
    result = dict(ventilation=enabled,slot_count=len(slots),slots=slots,open_area_mm2=len(slots)*width*length,nominal_bridge_mm=pitch-width if enabled else None,checks=checks,inter_half_collision=inter,static_geometry_valid=valid,thermal_performance_verified=False,physical_snap_fit_verified=False,warnings=['Roof ventilation pattern is a prototype, not a thermal simulation. Plug access, elastic engagement and printability remain unverified.'])
    result.update(joint_style=joint_style, lip_segments=snap.get('lip_segments', []))
    (out/'report.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))
    if not valid:
        raise ValueError('Static geometry checks failed.')
    for name,part in [('lower',lower),('upper',upper)]:
        cq.exporters.export(part,str(out/f'{name}.step'))
        printable = part if name=='lower' else part.rotate((0,0,0),(1,0,0),180)
        printable = printable.translate((0,0,-printable.val().BoundingBox().zmin))
        cq.exporters.export(printable,str(out/f'{name}_print.stl'))
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('step_path')
    p.add_argument('--output',default='ventilation_results')
    p.add_argument('--no-ventilation',action='store_true')
    a=p.parse_args()
    generate_ventilation(a.step_path,a.output,not a.no_ventilation)
