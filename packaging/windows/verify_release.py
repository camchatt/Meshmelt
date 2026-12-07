"""Launch and verify the portable EXE in a clean worker environment."""
from pathlib import Path
import os,subprocess,time,sys,importlib.util,argparse
root=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('--folder',type=Path,default=root/'dist/MeshToCAD');p.add_argument('--profile',type=Path,default=root/'validation/frozen-verified');a=p.parse_args();profile=a.profile.resolve();profile.mkdir(parents=True,exist_ok=True)
runtime=profile/'desktop-runtime.json';runtime.unlink(missing_ok=True)
env=os.environ.copy();env.pop('PYTHONPATH',None);env.pop('PYTHONHOME',None);env['PATH']=os.environ.get('SystemRoot','C:/Windows')+'/System32'
exe=a.folder.resolve()/'MeshToCAD.exe'
with (profile/'launcher.log').open('wb') as log:
 process=subprocess.Popen([str(exe),'--no-browser','--data-dir',str(profile)],env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
 try:
  deadline=time.monotonic()+60
  while not runtime.is_file():
   if process.poll() is not None:raise RuntimeError('EXE exited '+str(process.returncode))
   if time.monotonic()>deadline:raise TimeoutError('EXE startup timeout')
   time.sleep(.1)
  spec=importlib.util.spec_from_file_location('release_smoke',root/'packaging/windows/smoke_standalone.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
  sys.argv=['smoke_standalone',str(profile)];module.main()
  process.wait(timeout=30);assert process.returncode==0,process.returncode
 finally:
  if process.poll() is None:process.terminate();process.wait(timeout=15)
