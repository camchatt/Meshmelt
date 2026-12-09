"""Supervised immutable unseen-set workflow; every outcome is retained."""
from pathlib import Path
import argparse,json,time,subprocess,sys,os,hashlib,re,datetime
p=argparse.ArgumentParser();p.add_argument('--label',required=True);p.add_argument('--code-root',type=Path,required=True);p.add_argument('--strategy',required=True);p.add_argument('--timeout',type=float,default=90);a=p.parse_args()
APP=Path(__file__).resolve().parents[1];ROOT=APP.parent if APP.name=='app' else APP;manifest=json.loads((ROOT/'app/fixtures/broad-unseen-2026-12-09/FROZEN-MANIFEST.json').read_text());out=ROOT/'releases/broad-unseen-2026-12-09'/a.label;out.mkdir(parents=True,exist_ok=True);results=[]
for case in manifest['cases']:
 source=Path(case['path']);source=source if source.is_absolute() else APP/'fixtures/broad-unseen-2026-12-09'/source;before=hashlib.sha256(source.read_bytes()).hexdigest();assert before==case['sha256'];folder=out/case['id'];folder.mkdir(exist_ok=True);(folder/'original.stl').write_bytes(source.read_bytes());rec={'id':case['id'],'source_sha256':before,'triangles':case['triangles'],'strategy':a.strategy,'code_root':str(a.code_root),'supervisor_timeout_seconds':a.timeout};start=time.perf_counter();env=os.environ.copy();env['PYTHONPATH']=str(a.code_root);env['PYTHONDONTWRITEBYTECODE']='1'
 print('BEGIN',a.label,case['id'],flush=True)
 try:
  for action in ['prepare','convert']:
   remaining=a.timeout-(time.perf_counter()-start)
   if remaining<=0:raise subprocess.TimeoutExpired(action,a.timeout)
   args=[sys.executable,'-u','-m','recovery.browser_worker',action,str(folder)]
   if action=='convert':args+=['--policy','analytic','--strategy',a.strategy,'--tolerance','.1','--strategy-options-json','{"max_deviation_mm":0.1}']
   with (folder/(action+'.log')).open('wb') as log:child=subprocess.run(args,cwd=a.code_root,env=env,stdout=log,stderr=log,timeout=remaining,creationflags=subprocess.CREATE_NO_WINDOW)
   if child.returncode not in (0,2):raise RuntimeError(action+' failed: '+(folder/(action+'.log')).read_text(errors='replace')[-1200:])
  q=json.loads((folder/'candidate.evaluation.json').read_text());raw=json.loads((folder/'candidate.construction.json').read_text()) if (folder/'candidate.construction.json').exists() else {};rec.update(status='accepted' if q['acceptance']['accepted'] else 'warned_download' if q.get('download',{}).get('allowed') else 'blocked',accepted=q['acceptance']['accepted'],download=q.get('download'),surface_counts=q['step_quality']['surface_type_counts'],faces=sum(q['step_quality']['surface_type_counts'].values()),fit_target_mm=q['target_tolerance_mm'],forward_max_mm=q['fidelity']['mesh_to_step_proxy']['max_mm'],reverse_max_mm=q['fidelity']['step_surface_to_mesh']['max_mm'],source_facet_area_pct=raw.get('unresolved_area_pct'),builder_fallback_regions=raw.get('faces_fallback'),builder_fallback_area_pct=raw.get('builder_fallback_source_area_pct'),retained_facet_union_area_pct=raw.get('retained_facet_source_union_area_pct',max(raw.get('unresolved_area_pct',0),raw.get('builder_fallback_source_area_pct',0))),fully_smooth_source_coverage=q.get('representation',{}).get('fully_smooth_source_coverage',False),smooth_success=bool(q.get('download',{}).get('allowed') and q.get('representation',{}).get('fully_smooth_source_coverage') and sum(n for kind,n in q['step_quality']['surface_type_counts'].items() if kind!='plane')>0),reconstruction=q.get('reconstruction'),preview_ready=(folder/'candidate.display.json').exists(),acceptance=q['acceptance'])
  logs='\n'.join((folder/(act+'.log')).read_text(errors='replace') for act in ['prepare','convert']);first=re.search(r'\[([^]]+)\] STAGE inspect:',logs);last=list(re.finditer(r'\[([^]]+)\] STAGE complete:',logs))
  if first and last:rec['inspect_through_preview_seconds']=(datetime.datetime.fromisoformat(last[-1].group(1))-datetime.datetime.fromisoformat(first.group(1))).total_seconds()
 except subprocess.TimeoutExpired:rec.update(status='timeout',error='Fixed frozen per-case supervisor budget exceeded; native worker terminated')
 except Exception as exc:rec.update(status='failed',error=str(exc))
 rec['process_wall_seconds']=time.perf_counter()-start;rec['source_immutable']=hashlib.sha256(source.read_bytes()).hexdigest()==before;results.append(rec);(out/'results.json').write_text(json.dumps(results,indent=2,default=str));print('END',case['id'],rec['status'],rec.get('surface_counts'),round(rec['process_wall_seconds'],2),flush=True)
print('COMPLETE',a.label,flush=True)
