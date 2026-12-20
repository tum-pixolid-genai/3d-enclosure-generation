import argparse
import json
from pathlib import Path
import cadquery as cq
from geometry.split_model import generate_split
from geometry.assembly_verification import detect_collision


def generate_snap_fit(step_path, output='snap_fit_results', gap=0.35, joint_style='external'):
    if not 0.2 <= gap <= 0.6:
        raise ValueError('Clip clearance must be between 0.2 and 0.6 mm.')
    out = Path(output)
    base = out / 'split'
    split = generate_split(step_path, str(base))
    envelope = json.loads((base/'envelope/report.json').read_text())
    lower = cq.importers.importStep(str(base/'lower.step'))
    upper = cq.importers.importStep(str(base/'upper.step'))
    board = cq.importers.importStep(str(base/'envelope/board_aligned.step'))
    d = envelope['dimensions']
    z = split['split_z_mm']
    # External cantilever clips on the two port-free walls of this Pi 4 prototype.
    # Local X points outward; local Z is relative to the split plane.
    beam = 1.4
    reach = 1.2 + gap
    width = 8.0
    def prism(points):
        return cq.Workplane('XZ').polyline(points).close().extrude(width/2, both=True)
    catch = prism([(-.3,-4.8),(1.2,-4.8),(1.2,-3.4),(-.3,-1.9)])
    clip = prism([(-.3,4),(reach+beam,4),(reach+beam,-7),
                  (reach,-7),(0.5,-5.15),(reach,-5.15),(reach,1.5),(-.3,1.5)])
    if joint_style not in ('external', 'lip', 'lip_snap'):
        raise ValueError('Unknown joint style')
    segments = []
    positions = []
    if joint_style != 'external':
        from geometry.lip_joint_model import apply_lip_joint
        lower, upper, segments = apply_lip_joint(lower, upper, envelope, z, joint_style == 'lip_snap')
    else:
        for face, radius, angle, offsets in [
            ('x-',d['outer_width_mm']/2,180,[-15,15]),
            ('y+',d['outer_length_mm']/2,90,[-25,25])]:
            if any(c['face']==face for c in envelope['cutouts']):
                raise ValueError('Prototype clip wall contains a connector opening.')
            for u in offsets:
                def place(part):
                    return part.translate((radius,u,z)).rotate((0,0,0),(0,0,1),angle)
                lower = lower.union(place(catch))
                upper = upper.union(place(clip))
                positions.append(dict(face=face,local_offset_mm=u))
    checks = {}
    for name, part in [('lower',lower),('upper',upper)]:
        solids = part.solids().vals()
        checks[name] = dict(solid_count=len(solids),geometry_valid=len(solids)==1 and all(s.isValid() for s in solids),collision=detect_collision(part,board))
    inter = detect_collision(lower,upper)
    valid = all(c['geometry_valid'] and not c['collision']['collision_detected'] for c in checks.values()) and not inter['collision_detected']
    result = dict(split_z_mm=z,clip_count=len(positions),clip_positions=positions,clearance_mm=gap,beam_thickness_mm=beam,checks=checks,inter_half_collision=inter,static_geometry_valid=valid,physical_snap_fit_verified=False,warnings=['External clips are a Pi 4 prototype. Elastic deformation, retention, fatigue, plug access and printability are not verified.'])
    result.update(joint_style=joint_style, lip_segments=segments)
    if joint_style != 'external':
        result.pop('beam_thickness_mm')
        result.pop('clearance_mm')
        result['clip_positions'] = [dict(face=x['face'], local_offset_mm=u) for x in segments for u in x['detent_offsets_mm']]
        result.update(clip_count=sum(x['detents'] for x in segments), warnings=['Recessed lip prototype; physical fit, retention and printing unverified.'])
    (out/'report.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))
    if not valid:
        raise ValueError('Static geometry checks failed; final print files not exported.')
    for name,part in [('lower',lower),('upper',upper)]:
        cq.exporters.export(part,str(out/f'{name}.step'))
        printable = part if name=='lower' else part.rotate((0,0,0),(1,0,0),180)
        printable = printable.translate((0,0,-printable.val().BoundingBox().zmin))
        cq.exporters.export(printable,str(out/f'{name}_print.stl'))
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('step_path')
    p.add_argument('--output',default='snap_fit_results')
    p.add_argument('--gap',type=float,default=.35)
    a=p.parse_args()
    generate_snap_fit(a.step_path,a.output,a.gap)
