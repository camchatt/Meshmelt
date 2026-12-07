"""Verify a renamed portable build without rerunning unchanged geometry reconstruction."""
from pathlib import Path
import argparse,hashlib,json,os,re,subprocess,time,urllib.request

def main():
 p=argparse.ArgumentParser(__doc__);p.add_argument('--folder',type=Path,required=True);p.add_argument('--profile',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 exe=(a.folder/'Meshmelt.exe').resolve();profile=a.profile.resolve();profile.mkdir(parents=True,exist_ok=True)
 env=os.environ.copy();env.pop('PYTHONPATH',None);env.pop('PYTHONHOME',None);env['PATH']=os.environ.get('SystemRoot','C:/Windows')+'/System32'
 runtime=profile/'desktop-runtime.json';proc=None
 with (profile/'launch.log').open('wb') as log:
  try:
   proc=subprocess.Popen([str(exe),'--no-browser','--data-dir',str(profile)],env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
   deadline=time.monotonic()+60
   while not runtime.exists():
    if proc.poll() is not None:raise RuntimeError('Executable exited '+str(proc.returncode))
    if time.monotonic()>deadline:raise TimeoutError('Runtime file not created')
    time.sleep(.1)
   base='http://127.0.0.1:'+str(json.loads(runtime.read_text(encoding='utf-8'))['port'])
   def request(path,body=None,headers=None):
    req=urllib.request.Request(base+path,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json',**(headers or {})})
    with urllib.request.urlopen(req,timeout=30) as r:return r.read()
   while True:
    try:status=json.loads(request('/api/desktop/status'));break
    except OSError:
     if time.monotonic()>deadline:raise
     time.sleep(.1)
   assert status['version']=='0.1.12' and status['frozen']
   html=request('/').decode();assert '<title>Meshmelt</title>' in html
   asset=re.search(r'src="([^" ]+\.js)"',html).group(1);js=request(asset).decode()
   assert 'Meshmelt' in js and 'Meshmelt.exe' in js and 'Mesh to CAD' not in js and 'MeshToCAD.exe' not in js
   assert '/assets/brand/meshmelt-logo-reversed.svg' in js and 'rel="icon"' in html
   for name in ('meshmelt-logo-reversed.svg','meshmelt-mark.svg','meshmelt.ico','favicon-256.png'):
    payload=request('/assets/brand/'+name);expected=(a.folder/'_internal/web/assets/brand'/name).read_bytes();assert payload==expected and len(payload)>0
   duplicate=subprocess.run([str(exe),'--no-browser','--data-dir',str(profile)],env=env,timeout=20,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
   assert duplicate.returncode==0
   assert json.loads(runtime.read_text(encoding='utf-8'))['pid']==status['pid']
   job=json.loads(request('/api/mesh/samples/plate',{}));deadline=time.monotonic()+60
   while True:
    job=json.loads(request('/api/mesh/jobs/'+job['id']))
    if job['status'] not in ('preparing','running'):break
    if time.monotonic()>deadline:raise TimeoutError('Sample preparation timed out')
    time.sleep(.1)
   assert job['status']=='ready' and job['source_preview_ready'],job
   token=json.loads(re.search(r'window\.meshToCadSession=("[^"\r\n]+")',html).group(1))
   request('/api/desktop/quit',{}, {'X-Mesh-To-Cad-Session':token});proc.wait(timeout=30);assert proc.returncode==0
   result={'passed':True,'version':status['version'],'browser_title':'Meshmelt','launcher':'Meshmelt.exe','frozen':True,'ui_branding':True,'bundled_assets':True,'approved_logo_served':True,'favicon_served':True,'single_instance':True,'sample_preview':True,'clean_shutdown':True,'executable_sha256':hashlib.file_digest(exe.open('rb'),'sha256').hexdigest(),'environment':'PATH restricted to System32; PYTHONPATH/PYTHONHOME removed','scope':'Portable launch and branding smoke; unchanged geometry reconstruction not rerun.'}
   a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8');print(json.dumps(result,indent=2))
  finally:
   if proc is not None and proc.poll() is None:proc.terminate();proc.wait(timeout=15)
if __name__=='__main__':main()
