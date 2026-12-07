"""One full CPU intent conversion, explicitly selecting validation reuse policy."""
from pathlib import Path
import argparse,sys,time,json
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from recovery.bolt_recovery import reconstruct_intent

parser=argparse.ArgumentParser(__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--reuse',action='store_true')
parser.add_argument('--source',type=Path,required=True)
parser.add_argument('--intent-json',required=True,help='Confirmed thread_pitch_mm, head_diameter_mm and overall_length_mm JSON')
args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
source=args.source
if source.resolve()==(args.output/'candidate.step').resolve():parser.error('Candidate output must differ from the immutable source')
if (args.output/'candidate.step').exists() or (args.output/'candidate.evaluation.json').exists():parser.error('Use a new output directory to preserve prior benchmark results')
options={'reuse_validation':args.reuse}
start=time.perf_counter()
report=reconstruct_intent(source,args.output/'candidate.step',.01,json.loads(args.intent_json),
                          progress=lambda stage,message:print(time.strftime('%H:%M:%S'),stage,message,flush=True),**options)
(args.output/'benchmark.json').write_text(json.dumps({'wall_seconds':time.perf_counter()-start,'reuse':args.reuse,'acceptance':report['acceptance'],'conversion_seconds':report['total_seconds']},indent=2))
print('DONE',report['total_seconds'],report['acceptance'],flush=True)
