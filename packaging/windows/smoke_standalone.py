"""Black-box frozen release verification over localhost, with no Python worker dependency."""
import argparse,json,time,urllib.request,urllib.error,re,hashlib,subprocess,os
from pathlib import Path

def main():
 p=argparse.ArgumentParser();p.add_argument('profile',type=Path);p.add_argument('--keep-open',action='store_true');p.add_argument('--expected-version',default='0.1.10');a=p.parse_args()
 runtime=json.loads((a.profile/'desktop-runtime.json').read_text());base='http://127.0.0.1:'+str(runtime['port'])
 def request(path,body=None,headers=None):
  data=None if body is None else json.dumps(body).encode()
  req=urllib.request.Request(base+path,data=data,headers={'Content-Type':'application/json',**(headers or {})})
  with urllib.request.urlopen(req,timeout=30) as r:return r.read()
 status=json.loads(request('/api/desktop/status'));assert status.get('frozen') is True;assert status['version'].split('-',1)[0]==a.expected_version;html=request('/').decode();assert 'window.meshToCadStandalone=true' in html
 asset=re.search(r'src="([^"]+\.js)"',html).group(1);assert len(request(asset))>100000
 environment=os.environ.copy();environment.pop('PYTHONPATH',None);environment.pop('PYTHONHOME',None);environment['PATH']=os.environ.get('SystemRoot','C:/Windows')+'/System32'
 duplicate=subprocess.run([status['executable'],'--no-browser','--data-dir',str(a.profile.resolve())],env=environment,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
 assert duplicate.returncode==0 and json.loads((a.profile/'desktop-runtime.json').read_text())['pid']==status['pid']
 print('Frozen UI, API and single-instance behavior started',base,flush=True)
 sample=json.loads(request('/api/mesh/samples/plate',{}))
 def wait(job_id,limit):
  until=time.monotonic()+limit;old=None
  while time.monotonic()<until:
   job=json.loads(request('/api/mesh/jobs/'+job_id));stage=job.get('progress',{}).get('stage')
   if stage!=old:print(stage,job['status'],flush=True);old=stage
   if job['status'] not in ('preparing','running'):return job
   time.sleep(.05)
  raise AssertionError('Timed out')
 ready=wait(sample['id'],60);assert ready['status']=='ready',ready
 source=request('/api/mesh/jobs/'+sample['id']+'/download/source')
 convert=json.loads(request('/api/mesh/jobs/'+sample['id']+'/convert',{'policy':'mesh','tolerance_mm':.01}))
 done=wait(convert['id'],300);assert done['status']=='complete',done.get('error')
 quality=done['quality'];assert quality['acceptance']['accepted']
 display=json.loads(request('/api/mesh/jobs/'+done['id']+'/display/candidate'));assert display['edge_source']=='brep_curves' and display['edge_positions']
 step=request('/api/mesh/jobs/'+done['id']+'/download/step');report=json.loads(request('/api/mesh/jobs/'+done['id']+'/download/report'))
 assert hashlib.sha256(step).hexdigest()==report['step_sha256'];assert hashlib.sha256(source).hexdigest()==report['source_sha256']
 result={'desktop_status':status,'url':base,'job_id':done['id'],'acceptance':quality['acceptance'],'surface_counts':quality['step_quality']['surface_type_counts'],'forward_max_mm':quality['fidelity']['mesh_to_step_proxy']['max_mm'],'reverse_max_mm':quality['fidelity']['step_surface_to_mesh']['max_mm'],'download_step_bytes':len(step),'candidate_edge_segments':len(display['edge_positions'])//6,'source_immutable':True,'step_download_hash_matches':True,'ui_assets_served':True,'single_instance_verified':True,'launcher_environment':'PATH restricted to Windows directories; PYTHONPATH and PYTHONHOME removed before EXE launch'}
 # Malformed mesh must fail promptly, not open a hidden modal worker dialog.
 boundary='MeshToCADSmokeBoundary';payload=('--'+boundary+'\r\nContent-Disposition: form-data; name="file"; filename="broken.stl"\r\nContent-Type: application/octet-stream\r\n\r\nnot-a-mesh\r\n--'+boundary+'--\r\n').encode()
 invalid_request=urllib.request.Request(base+'/api/mesh/jobs',data=payload,headers={'Content-Type':'multipart/form-data; boundary='+boundary})
 invalid=json.loads(urllib.request.urlopen(invalid_request,timeout=30).read());failed=wait(invalid['id'],30);assert failed['status']=='failed',failed
 result['malformed_worker_exits_without_modal']=True
 # Preserve both policies; smooth analytic may truthfully reject the strict mesh target.
 sample=json.loads(request('/api/mesh/samples/plate',{}));wait(sample['id'],60)
 smooth=json.loads(request('/api/mesh/jobs/'+sample['id']+'/convert',{'policy':'analytic','tolerance_mm':.01}))
 smooth_done=wait(smooth['id'],300);assert smooth_done['status'] in ('complete','rejected'),smooth_done.get('error')
 sq=smooth_done['quality'];assert sq['acceptance']['valid_complete_solid'] and sq['acceptance']['has_recovered_curved_faces'] and sq['acceptance']['source_immutable']
 assert sq['step_quality']['surface_type_counts'].get('cylinder',0)>0
 smooth_report=json.loads(request('/api/mesh/jobs/'+smooth['id']+'/download/report'))
 if smooth_done['status']=='complete' and sq['acceptance']['accepted']:
  smooth_step=request('/api/mesh/jobs/'+smooth['id']+'/download/step')
  assert hashlib.sha256(smooth_step).hexdigest()==smooth_report['step_sha256']
  export_check='accepted export hash verified'
 else:
  try:request('/api/mesh/jobs/'+smooth['id']+'/download/step')
  except urllib.error.HTTPError as error:assert error.code==409,error.code
  else:raise AssertionError('Rejected candidate was offered as a STEP export')
  export_check='rejected STEP export blocked'
 result['smooth_analytic']={'acceptance':sq['acceptance'],'surface_counts':sq['step_quality']['surface_type_counts'],'forward_max_mm':sq['fidelity']['mesh_to_step_proxy']['max_mm'],'reverse_max_mm':sq['fidelity']['step_surface_to_mesh']['max_mm'],'status':smooth_done['status'],'export_check':export_check}
 assert request('/api/mesh/jobs/'+sample['id']+'/download/source')==source
 result['both_modes_source_immutable']=True

 # Primary UI sample must restore only the owner's confirmed dimensions.
 expected_intent={'thread_pitch_mm':1.5,'head_diameter_mm':16.0,'overall_length_mm':34.8}
 bolt=json.loads(request('/api/mesh/samples/bolt',{}));assert bolt['intent']==expected_intent
 bolt_ready=wait(bolt['id'],60);assert bolt_ready['status']=='ready',bolt_ready
 assert bolt_ready['intent']==expected_intent and bolt_ready['policy']=='analytic'
 bolt_source=request('/api/mesh/jobs/'+bolt['id']+'/download/source')
 bolt_sha=hashlib.sha256(bolt_source).hexdigest()
 assert bolt_sha=='d852412ab1b73b6409dd1e366e3f68251e475fa70949b4d60cd816c9fc679670'
 saved=json.loads((a.profile/'mesh-jobs'/bolt['id']/'job.json').read_text(encoding='utf8'))
 assert saved['intent']==expected_intent
 result['bolt_sample']={'source_sha256':bolt_sha,'confirmed_intent':expected_intent,'intent_persisted':True,'source_preview_ready':bolt_ready['source_preview_ready']}


 # Exercise real frozen importers, original downloads and project replacement.
 import sys
 sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
 from tests.test_mesh_import_repair import package_model,model_xml
 import trimesh
 format_results={}
 for name,data in [('boxes.obj',trimesh.creation.box().export(file_type='obj').encode()),('assembly.3mf',package_model(model_xml()))]:
  boundary='MeshImportSmokeBoundary'
  payload=(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()+data+f'\r\n--{boundary}--\r\n'.encode()
  req=urllib.request.Request(base+'/api/mesh/jobs',data=payload,headers={'Content-Type':'multipart/form-data; boundary='+boundary})
  imported=json.loads(urllib.request.urlopen(req,timeout=30).read());prepared=wait(imported['id'],60)
  assert prepared['status']=='ready' and prepared['repair']['status']=='ready',prepared
  assert request('/api/mesh/jobs/'+imported['id']+'/download/original')==data
  assert prepared['cleaned_mesh_ready'] and request('/api/mesh/jobs/'+imported['id']+'/download/cleaned')
  assert json.loads(request('/api/mesh/project'))['job_id']==imported['id']
  format_results[name]={'triangles':prepared['source_info']['health']['triangles'],'original_immutable':True,'cleaned_download':True}
 # Optional actual customer 3MF regression; keep the private model outside Git.
 real_3mf=os.environ.get('MESH_TO_CAD_SMOKE_3MF')
 if real_3mf:
  data=Path(real_3mf).read_bytes();boundary='Actual3MFRegression'
  payload=(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="actual.3mf"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()+data+f'\r\n--{boundary}--\r\n'.encode()
  req=urllib.request.Request(base+'/api/mesh/jobs',data=payload,headers={'Content-Type':'multipart/form-data; boundary='+boundary})
  imported=json.loads(urllib.request.urlopen(req,timeout=30).read());prepared=wait(imported['id'],360)
  assert prepared['status']=='ready',prepared.get('error')
  assert prepared['import_report']['triangles']>0
  assert prepared['finished_at']>=prepared['started_at']
  if prepared['source_info']['health']['triangles']>500000:
   try:request('/api/mesh/jobs/'+imported['id']+'/convert',{'policy':'analytic','tolerance_mm':.01})
   except urllib.error.HTTPError as error:assert error.code==400
   else:raise AssertionError('Dense mesh was allowed to start CAD recovery')
  assert request('/api/mesh/jobs/'+imported['id']+'/download/original')==data
  result['actual_3mf']={'original_sha256':hashlib.sha256(data).hexdigest(),'triangles':prepared['import_report']['triangles'],'instances':len(prepared['import_report']['instances']),'repair_status':prepared['repair']['status'],'original_immutable':True,'preview_ready':prepared['source_preview_ready']}
 duplicate=subprocess.run([status['executable'],'--no-browser','--data-dir',str(a.profile.resolve())],env=environment,timeout=20,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
 assert duplicate.returncode==0 and json.loads(request('/api/mesh/project'))['job_id'] is None
 result['common_format_imports']=format_results;result['relaunch_clears_project']=True
 result['poll_interval_seconds']=.05
 (a.profile/'standalone-smoke-result.json').write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2))
 if not a.keep_open:
  token=json.loads(re.search(r'window.meshToCadSession=("[^"]+")',html).group(1))
  request('/api/desktop/quit',{}, {'X-Mesh-To-Cad-Session':token});print('Quit requested',flush=True)

if __name__=='__main__':main()
