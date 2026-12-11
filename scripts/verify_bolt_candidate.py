"""Actual packaged primary bolt sample conversion, isolated profile."""
import argparse,hashlib,json,os,re,subprocess,time,urllib.request
from pathlib import Path

def main():
 p=argparse.ArgumentParser(__doc__);p.add_argument('--exe',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 root=a.output.resolve();root.mkdir(parents=True,exist_ok=False);env=os.environ.copy()
 for k in list(env):
  if k in ('PYTHONPATH','PYTHONHOME') or k.startswith('MESH_TO_CAD_'):env.pop(k,None)
 env['PATH']=env.get('SystemRoot','C:/Windows')+'/System32';token=None;base=None
 def request(path,body=None,headers=None):
  req=urllib.request.Request(base+path,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json',**(headers or {})})
  with urllib.request.urlopen(req,timeout=30) as r:return r.read()
 def wait(j,limit=900):
  end=time.monotonic()+limit
  while time.monotonic()<end:
   d=json.loads(request('/api/mesh/jobs/'+j))
   if d['status'] not in ('preparing','running'):return d
   time.sleep(.25)
  raise TimeoutError('Bolt conversion deadline')
 with (root/'launcher.log').open('wb') as log:
  proc=subprocess.Popen([str(a.exe.resolve()),'--no-browser','--data-dir',str(root/'profile')],env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
  try:
   runtime=root/'profile/desktop-runtime.json';end=time.monotonic()+60
   while not runtime.exists():
    if proc.poll() is not None or time.monotonic()>end:raise RuntimeError('Startup failed')
    time.sleep(.2)
   base='http://127.0.0.1:'+str(json.loads(runtime.read_text())['port'])
   html=request('/').decode();token=json.loads(re.search(r'window.meshToCadSession=("[^"\r\n]+")',html).group(1))
   bolt=json.loads(request('/api/mesh/samples/bolt',{}));ready=wait(bolt['id'],60);assert ready['status']=='ready'
   original=request('/api/mesh/jobs/'+bolt['id']+'/download/original');start=time.perf_counter()
   converted=json.loads(request('/api/mesh/jobs/'+bolt['id']+'/convert',{'policy':'analytic','strategy':'auto','tolerance_mm':.01,'intent':bolt['intent']}));done=wait(converted['id'])
   (root/'job.json').write_text(json.dumps(done,indent=2));quality=done.get('quality') or {}
   result={'status':done['status'],'seconds':time.perf_counter()-start,'intent':bolt['intent'],'acceptance':quality.get('acceptance'),'criteria_policy':quality.get('criteria_policy'),'original_immutable':request('/api/mesh/jobs/'+bolt['id']+'/download/original')==original,'executable_sha256':hashlib.sha256(a.exe.read_bytes()).hexdigest()}
   if done['status']=='complete':
    step=request('/api/mesh/jobs/'+done['id']+'/download/step');(root/'candidate.step').write_bytes(step);result['download_hash_matches']=hashlib.sha256(step).hexdigest()==quality['step_sha256'];result['preview_ready']=bool(json.loads(request('/api/mesh/jobs/'+done['id']+'/display/candidate')).get('positions'))
   (root/'results.json').write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2),flush=True)
  finally:
   if proc.poll() is None:
    try:request('/api/desktop/quit',{}, {'X-Mesh-To-Cad-Session':token});proc.wait(timeout=30)
    except Exception:proc.terminate();proc.wait(timeout=15)
if __name__=='__main__':main()
