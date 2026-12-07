"""Launch the portable EXE with no developer Python/PATH dependency."""
from pathlib import Path
import os,subprocess,time,sys,importlib.util,argparse,json,urllib.request,re,hashlib


def main():
 root=Path(__file__).resolve().parents[2];p=argparse.ArgumentParser(__doc__)
 p.add_argument('--folder',type=Path,default=root/'dist/MeshToCAD');p.add_argument('--profile',type=Path,required=True)
 p.add_argument('--expected-version',default='0.1.10');p.add_argument('--startup-only',action='store_true');a=p.parse_args()
 profile=a.profile.resolve();profile.mkdir(parents=True,exist_ok=True);runtime=profile/'desktop-runtime.json'
 if runtime.exists():raise FileExistsError('Use an isolated profile without an existing app runtime')
 env=os.environ.copy();env.pop('PYTHONPATH',None);env.pop('PYTHONHOME',None);env['PATH']=os.environ.get('SystemRoot','C:/Windows')+'/System32'
 exe=a.folder.resolve()/'MeshToCAD.exe';start=time.perf_counter();process=None
 with (profile/'launcher.log').open('wb')as log:
  process=subprocess.Popen([str(exe),'--no-browser','--data-dir',str(profile)],env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt'else 0)
  try:
   deadline=time.monotonic()+60
   while not runtime.is_file():
    if process.poll()is not None:raise RuntimeError('EXE exited '+str(process.returncode))
    if time.monotonic()>deadline:raise TimeoutError('EXE startup timeout')
    time.sleep(.1)
   if not a.startup_only:
    spec=importlib.util.spec_from_file_location('release_smoke',root/'packaging/windows/smoke_standalone.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    sys.argv=['smoke_standalone',str(profile),'--expected-version',a.expected_version];module.main()
   else:
    info=json.loads(runtime.read_text(encoding='utf-8'));base='http://127.0.0.1:'+str(info['port'])
    def read(path):
     with urllib.request.urlopen(base+path,timeout=10)as response:return response.read()
    while True:
     try:status=json.loads(read('/api/desktop/status'));break
     except OSError:
      if time.monotonic()>deadline:raise
      time.sleep(.1)
    if not status.get('frozen')or status['version'].split('-',1)[0]!=a.expected_version:raise RuntimeError('Unexpected frozen app/version')
    html=read('/').decode('utf-8');asset=re.search(r'src="([^" ]+\.js)"',html)
    if not asset or len(read(asset.group(1)))<100000:raise RuntimeError('Bundled UI asset unavailable')
    token=json.loads(re.search(r'window\.meshToCadSession=("[^"\r\n]+")',html).group(1))
    req=urllib.request.Request(base+'/api/desktop/quit',data=b'',headers={'X-Mesh-To-Cad-Session':token})
    urllib.request.urlopen(req,timeout=10).close()
    with exe.open('rb')as stream:sha=hashlib.file_digest(stream,'sha256').hexdigest()
    result={'passed':True,'version':status['version'],'frozen':True,'ui_assets_served':True,'executable_sha256':sha,
     'startup_seconds':time.perf_counter()-start,'environment':'PATH restricted to Windows System32; PYTHONPATH/PYTHONHOME removed',
     'scope':'Extracted portable startup/API/UI smoke. Existing matching-EXE geometry verification is separate.'}
    (profile/'startup-smoke-result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8');print(json.dumps(result,indent=2),flush=True)
   process.wait(timeout=30)
   if process.returncode:raise RuntimeError('EXE exit '+str(process.returncode))
  finally:
   if process is not None and process.poll()is None:process.terminate();process.wait(timeout=15)


if __name__=='__main__':main()
