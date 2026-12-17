import argparse
import json
import math
from pathlib import Path
import cadquery as cq


def check_path(lower, board, step_mm=0.5, tolerance=0.01):
    if not math.isfinite(step_mm) or step_mm <= 0:
        raise ValueError('step_mm must be positive and finite')
    shell = lower.val()
    sb = shell.BoundingBox()
    solids = board.solids().vals()
    bounds = [(s, s.BoundingBox()) for s in solids]
    start = max(0, sb.zmax - min(b.zmin for _, b in bounds) + 1)
    count = math.ceil(start / step_mm)
    samples = []
    for i in range(count + 1):
        dz = start * (count-i) / count if count else 0
        volume = 0.0
        for solid, b in bounds:
            if (b.zmin+dz >= sb.zmax or b.zmax+dz <= sb.zmin or
                b.xmin >= sb.xmax or b.xmax <= sb.xmin or
                b.ymin >= sb.ymax or b.ymax <= sb.ymin):
                continue
            overlap = shell.intersect(solid.translate((0,0,dz)))
            volume += sum(s.Volume() for s in overlap.Solids())
        samples.append(dict(offset_z_mm=round(dz,6), collision_volume_mm3=round(volume,6), collision=volume>tolerance))
    failures = [s for s in samples if s['collision']]
    return dict(sampled_path_clear=not failures, sample_count=len(samples), maximum_step_mm=step_mm,
                volume_tolerance_mm3=tolerance, maximum_collision_volume_mm3=max(s['collision_volume_mm3'] for s in samples),
                failed_samples=failures, samples=samples, continuous_path_verified=False,
                physical_assembly_verified=False, upper_snap_engagement_verified=False,
                method='Vertical PCB insertion into lower shell; discrete rigid-body samples; summed component intersection volumes.')


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--results',default='ventilation_results')
    p.add_argument('--step-mm',type=float,default=0.5)
    a=p.parse_args()
    root=Path(a.results)
    lower=cq.importers.importStep(str(root/'lower.step'))
    board=cq.importers.importStep(str(root/'snap_fit/split/envelope/board_aligned.step'))
    report=check_path(lower,board,a.step_mm)
    (root/'assembly_path_report.json').write_text(json.dumps(report,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k!='samples'},indent=2))
    if not report['sampled_path_clear']:
        raise SystemExit(1)

if __name__=='__main__':
    main()
