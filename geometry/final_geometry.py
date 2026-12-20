import argparse
import json
from pathlib import Path
import cadquery as cq
from geometry.ventilation_model import generate_ventilation
from geometry.assembly_path_model import check_path
from geometry.board_analysis import analyze_board


from geometry.plug_access_model import verify_ports
from geometry.mesh_verification import verify_mesh
from geometry.port_clearance_model import enlarge_ports


def verify_existing(step_path, output):
    root=Path(output)
    envelope=json.loads((root/'snap_fit/split/envelope/report.json').read_text())
    static=json.loads((root/'report.json').read_text())
    lower,upper=[cq.importers.importStep(str(root/f'{name}.step')) for name in ('lower','upper')]
    board=cq.importers.importStep(str(root/'snap_fit/split/envelope/board_aligned.step'))
    ports=verify_ports([lower,upper],analyze_board(step_path),envelope)
    path=check_path(lower,board)
    meshes={name:verify_mesh(root/f'{name}_print.stl') for name in ('lower','upper')}
    report=dict(joint_style=static.get('joint_style','external'),lip_segments=static.get('lip_segments',[]),static_geometry_valid=static['static_geometry_valid'],assembly_path=path,ports=ports,mesh_checks=meshes,
                prototype_screen_pass=static['static_geometry_valid'] and path['sampled_path_clear'] and len(ports)==7 and all(p['gauges'][0]['clear'] for p in ports) and all(m['mesh_screen_pass'] for m in meshes.values()),
                physical_printability_verified=False,actual_plug_access_verified=False,physical_snap_fit_verified=False,
                warnings=['Connector housing gauges are sensitivity tests, not actual plug dimensions. Review slicer overhangs and supports; test physical clips and cables.'])
    (root/'final_report.json').write_text(json.dumps(report,indent=2))
    return report


def generate_final(step_path, output='final_results', ventilation=True, joint_style='external'):
    """Backend-callable Pi 4 prototype entry; does not change legacy modes."""
    generate_ventilation(step_path,output,ventilation,joint_style)
    enlarge_ports(step_path,output)
    return verify_existing(step_path,output)


if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('step_path',nargs='?',default='raspberry-pi-4.step'); p.add_argument('--output',default='ventilation_results'); p.add_argument('--generate',action='store_true'); p.add_argument('--expand-ports',action='store_true'); p.add_argument('--no-ventilation',action='store_true'); p.add_argument('--joint-style',choices=['external','lip','lip_snap'],default='external'); a=p.parse_args()
    if a.expand_ports and not a.generate: enlarge_ports(a.step_path,a.output)
    result=generate_final(a.step_path,a.output,not a.no_ventilation,a.joint_style) if a.generate else verify_existing(a.step_path,a.output)
    print(json.dumps({**result,'assembly_path':{k:v for k,v in result['assembly_path'].items() if k!='samples'}},indent=2))
    if not result['prototype_screen_pass']: raise SystemExit(1)
