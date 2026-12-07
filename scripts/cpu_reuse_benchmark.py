"""Profile actual validation and pair libigl one-shot/index queries, CPU only."""
from pathlib import Path
import argparse,sys,time,json,hashlib,platform
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from recovery import validation as validation

def signature(values):
    return [hashlib.sha256(np.ascontiguousarray(value).tobytes()).hexdigest() for value in values]

def measure_case(source,step,repeats):
    timings={};calls=[];originals={}
    for name in ('surface_proxy','read_step','solid_checks','face_info','exact_surface_points','source_health','distances'):
        original=getattr(validation,name);originals[name]=original
        def wrapped(*args,_name=name,_original=original,**kwargs):
            start=time.perf_counter();result=_original(*args,**kwargs)
            timings[_name]=timings.get(_name,0.)+time.perf_counter()-start
            if _name=='distances':calls.append((args,result))
            return result
        setattr(validation,name,wrapped)
    start=time.perf_counter()
    try:report=validation.validate(source,step)
    finally:
        for name,original in originals.items():setattr(validation,name,original)
    total=time.perf_counter()-start;paired=[]
    for args,reference in calls:
        points,vertices,faces=args
        cold=[];build=[];warm=[];equal=True
        for _ in range(repeats):
            start=time.perf_counter();baseline=validation.distances(points,vertices,faces);cold.append(time.perf_counter()-start)
            start=time.perf_counter();index=validation.DistanceIndex(vertices,faces);build.append(time.perf_counter()-start)
            start=time.perf_counter();actual=index.query(points);warm.append(time.perf_counter()-start)
            equal &= all(np.array_equal(a,b) for a,b in zip(reference,baseline)) and all(np.array_equal(a,b) for a,b in zip(reference,actual))
        paired.append({'queries':len(points),'target_vertices':len(vertices),'target_triangles':len(faces),
                       'one_shot_seconds':cold,'index_build_seconds':build,'index_query_seconds':warm,
                       'all_outputs_bit_identical':equal,'output_signatures':signature(reference)})
    return {'source':str(source),'source_sha256':validation.digest(source),'step':str(step),'step_sha256':validation.digest(step),
            'total_validation_seconds':total,'stage_seconds':timings,'distance_queries':paired,
            'acceptance':report['acceptance'],'fidelity':report['fidelity']}

def main():
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--repeats',type=int,default=3)
    parser.add_argument('--case',nargs=3,action='append',required=True,metavar=('NAME','SOURCE_STL','CANDIDATE_STEP'))
    args=parser.parse_args()
    if args.repeats<1:parser.error('--repeats must be positive')
    cases={name:(Path(source),Path(step)) for name,source,step in args.case}
    if len(cases)!=len(args.case):parser.error('Case names must be unique')
    if any(args.output.resolve()==path.resolve() for pair in cases.values() for path in pair):parser.error('Report output must differ from immutable geometry inputs')
    result={'python':sys.version,'platform':platform.platform(),'repeats':args.repeats,'cases':{}}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    for name,(source,step) in cases.items():
        result['cases'][name]=measure_case(source,step,args.repeats)
        args.output.write_text(json.dumps(result,indent=2));print(name,json.dumps(result['cases'][name]['stage_seconds']),flush=True)

if __name__=='__main__':main()
