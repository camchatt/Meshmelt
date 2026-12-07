"""Capture bounded real detector screening workloads without constructing CAD."""
from pathlib import Path
import argparse,hashlib,json,time
import numpy as np
import trimesh
import mesh2cad.fit as fit
from mesh2cad.segment import Segmenter

class BenchmarkComplete(BaseException):pass

def main():
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('mesh',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--max-calls',type=int,default=60)
    parser.add_argument('--seconds',type=float,default=15)
    args=parser.parse_args()
    before=hashlib.sha256(args.mesh.read_bytes()).hexdigest()
    original=fit._screen_starts;records=[];arrays={};start=time.perf_counter()
    def measured(kind,P,O,A):
        if len(records)>=args.max_calls or time.perf_counter()-start>=args.seconds:raise BenchmarkComplete()
        t=time.perf_counter();result=original(kind,P,O,A);elapsed=time.perf_counter()-t
        index=len(records);records.append({'kind':kind,'points':len(P),'axes':len(O),'cpu_seconds':elapsed})
        if kind=='cylinder':
            for name,value in [('points',P),('origins',O),('axes',A)]:arrays[f'case{index}_{name}']=np.array(value,copy=True)
        return result
    fit._screen_starts=measured
    try:
        mesh=trimesh.load(str(args.mesh),force='mesh',process=True)
        seg=Segmenter(mesh);seg.known_axes=[];seg.main_dirs=seg._main_dirs()
        free=np.ones(seg.np,dtype=bool)
        try:
            for seed in range(seg.np):
                for group in seg._seed_groups(seed,free):
                    for kind in ('cylinder','cone','torus'):
                        seg._try_kind(kind,group,free)
        except BenchmarkComplete:pass
    finally:fit._screen_starts=original
    report={'source_sha256':before,'source_immutable':before==hashlib.sha256(args.mesh.read_bytes()).hexdigest(),
            'scope':'Bounded detector seed traversal, not full conversion or an end-to-end speed claim',
            'elapsed_seconds':time.perf_counter()-start,'calls':records,
            'screen_cpu_seconds':sum(r['cpu_seconds'] for r in records)}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2))
    np.savez_compressed(args.output.with_suffix('.npz'),**arrays)
    print(json.dumps({k:v for k,v in report.items() if k!='calls'}))
    print(json.dumps({'calls':len(records),'cylinder_cases':len(arrays)//3,
                      'max_points':max((r['points'] for r in records),default=0),
                      'max_axes':max((r['axes'] for r in records),default=0)}))

if __name__=='__main__':main()
