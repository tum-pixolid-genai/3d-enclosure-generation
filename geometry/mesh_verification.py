import argparse
import json
from pathlib import Path

def verify_mesh(path):
    import struct
    from collections import Counter
    data=Path(path).read_bytes()
    n=struct.unpack_from('<I',data,80)[0]
    if len(data)!=84+50*n:
        raise ValueError('Expected binary STL')
    edges=Counter(); min_z=float('inf'); degenerate=0
    for i in range(n):
        v=struct.unpack_from('<12fH',data,84+50*i)
        pts=[tuple(round(x,6) for x in v[j:j+3]) for j in (3,6,9)]
        min_z=min(min_z,*(p[2] for p in pts))
        if len(set(pts))!=3: degenerate+=1
        for a,b in zip(pts,pts[1:]+pts[:1]): edges[tuple(sorted((a,b)))]+=1
    bad=sum(c!=2 for c in edges.values())
    return dict(triangles=n,nonmanifold_edges=bad,degenerate_triangles=degenerate,min_z_mm=min_z,mesh_screen_pass=n>0 and bad==0 and degenerate==0 and abs(min_z)<1e-5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--results', default='ventilation_results')
    root = Path(parser.parse_args().results)
    result = {name: verify_mesh(root/f'{name}_print.stl') for name in ('lower','upper')}
    (root/'mesh_report.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    if not all(m['mesh_screen_pass'] for m in result.values()):
        raise SystemExit(1)

if __name__ == '__main__':
    main()
