"""Recompile bounded application patches over the verified trim-test runtime.

Does not publish, update installed apps, or remove earlier builds.
"""
from pathlib import Path
import argparse, hashlib, json, shutil, types
from PyInstaller.archive.readers import CArchiveReader
from PyInstaller.archive.writers import CArchiveWriter, ZlibArchiveWriter
parser=argparse.ArgumentParser(__doc__)
parser.add_argument('--app-root',type=Path,default=Path(__file__).resolve().parents[1])
parser.add_argument('--base-folder',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
parser.add_argument('--version',default='0.1.13-rc.26-download-review.1')
args=parser.parse_args()
APP=args.app_root.resolve();BASE=args.base_folder.resolve();VERSION=args.version;OUT=args.output.resolve()
DEST=OUT/'Meshmelt';PATCHES=OUT/'patch-sources'
OUT.mkdir(parents=True,exist_ok=True);PATCHES.mkdir(exist_ok=True)
if not (APP/'frontend/dist/index.html').is_file():raise FileNotFoundError('Build frontend/dist before compiling the review')
if (OUT/'build-manifest.json').exists():raise FileExistsError('Preserve completed review builds')
def digest(path):
    with Path(path).open('rb') as file:return hashlib.file_digest(file,'sha256').hexdigest()
def find(code,name):return next(c for c in code.co_consts if isinstance(c,types.CodeType) and c.co_name==name)
def replace(code,name,new):
    old=find(code,name)
    assert (old.co_argcount,old.co_kwonlyargcount)==(new.co_argcount,new.co_kwonlyargcount),(name,'incompatible signature')
    return code.replace(co_consts=tuple(new if c is old else c for c in code.co_consts))
def source_code(name):
    file=APP/(name.replace('.','/')+'.py')
    return compile(file.read_text(encoding='utf8'),name.replace('.','/')+'.py','exec')
if digest(BASE/'Meshmelt.exe')!='8d0d1bfe10981aa3523abeedc5f39af55473defb837e9c2ed195f8bc140e0900':raise ValueError('Expected the verified rc.26-trim-test.1 executable')
archive=CArchiveReader(str(BASE/'Meshmelt.exe'));pyz=archive.open_embedded_archive('PYZ.pyz')
code={name:pyz.extract(name) for name,info in pyz.toc.items() if info[0]!=3}
original=dict(code)
# Replace only the route and facade method, preserving newer rc26 lifecycle/import behavior.
code['converter_app.mesh_routes']=replace(code['converter_app.mesh_routes'],'download',find(source_code('converter_app.mesh_routes'),'download'))
module='converter_app.services.mesh_jobs'
new_class=replace(find(code[module],'MeshJobs'),'get',find(find(source_code(module),'MeshJobs'),'get'))
code[module]=replace(code[module],'MeshJobs',new_class)
module='converter_app.candidate_download';assert module not in code;code[module]=source_code(module)
module='converter_app.desktop'
versions=[c for c in code[module].co_consts if isinstance(c,str) and c.startswith('0.1.13-rc.26')]
assert len(versions)==1
code[module]=code[module].replace(co_consts=tuple(VERSION if c==versions[0] else c for c in code[module].co_consts))
# Direct EXE launches also get an isolated review profile, even without the launcher.
review_data=compile("def user_data():\n    return Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))/'MeshToCAD'/VERSION\n",'converter_app/desktop.review_profile.py','exec')
code[module]=replace(code[module],'user_data',find(review_data,'user_data'))
entries=[(name,'-' if info[0]==3 else '__init__.py' if info[0]==1 else name+'.py','PYMODULE') for name,info in pyz.toc.items()]
entries.append(('converter_app.candidate_download','converter_app/candidate_download.py','PYMODULE'))
ZlibArchiveWriter(str(OUT/'patched.pyz'),entries,code)
class Writer(CArchiveWriter):
    def _write_entry(self,fp,e):return self._write_blob(fp,e[1],e[0],e[3],compress=e[2])
items=[(name,(OUT/'patched.pyz').read_bytes() if name=='PYZ.pyz' else archive.extract(name),value[3],value[4]) for name,value in archive.toc.items()]
items.extend((name,b'',False,'o') for name in archive.options)
Writer(str(OUT/'patched.pkg'),items,'python312.dll')
print('Compiled application patches; copying unchanged portable dependencies',flush=True)
shutil.copytree(BASE,DEST,dirs_exist_ok=True)
exe=DEST/'Meshmelt.exe';exe.write_bytes((BASE/'Meshmelt.exe').read_bytes()[:archive._start_offset]+(OUT/'patched.pkg').read_bytes())
shutil.copytree(APP/'frontend/dist',DEST/'_internal/web',dirs_exist_ok=True)
for rel in ('converter_app/candidate_download.py','converter_app/mesh_routes.py','converter_app/services/mesh_jobs.py','frontend/src/components/MeshWorkbench.tsx','frontend/src/lib/meshApi.ts','tests/test_candidate_download.py'):
    target=PATCHES/rel;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(APP/rel,target)
shutil.copy2(Path(__file__),PATCHES/'build_review.py')
check=CArchiveReader(str(exe)).open_embedded_archive('PYZ.pyz')
changed=[name for name,previous in original.items() if check.extract(name)!=previous]
expected={'converter_app.mesh_routes','converter_app.services.mesh_jobs','converter_app.desktop'}
assert set(changed)==expected,changed
assert 'converter_app.candidate_download' in check.toc
manifest={'version':VERSION,'purpose':'Private review only; no publication or installed-app update',
          'base_executable':str(BASE/'Meshmelt.exe'),'base_sha256':digest(BASE/'Meshmelt.exe'),
          'executable_sha256':digest(exe),'changed_modules':changed,
          'added_modules':['converter_app.candidate_download'],
          'patch_scope':{'converter_app.mesh_routes':'download function only','converter_app.services.mesh_jobs':'MeshJobs.get method only','converter_app.desktop':'runtime version and isolated review data profile only'},
          'frozen_geometry_modules_unchanged':True,'new_external_dependencies':[],
          'ui_files':{file.relative_to(APP/'frontend/dist').as_posix():digest(file) for file in (APP/'frontend/dist').rglob('*') if file.is_file()},
          'source_patch_directory':'patch-sources','acceptance_checks_unchanged':True}
(OUT/'build-manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
notes='Meshmelt 0.1.13-rc.26-download-review.1 - PRIVATE REVIEW\n\nExtract the entire ZIP. Open Meshmelt/Start-Meshmelt-Review.cmd or Meshmelt.exe.\nThis review uses its own data profile; installed apps and their jobs are unchanged.\n\nChanges:\n- Finished generated STEP candidates remain downloadable with clear warnings.\n- Failed or unverified quality checks appear by name and exact check ID.\n- Download STEP anyway does not relabel a rejected result as validated.\n- The source viewport shows original and cleaned mesh face counts (triangles).\n- BRep candidate shows final CAD face count, not preview tessellation triangles.\n- STEP downloads use the original filename stem plus _meshmelt.step.\n\nThis is based on rc.26-trim-test.1. All frozen geometry modules are unchanged.\nOnly the download route, public job facade, warning helper, UI and isolated review\nprofile/version were compiled into this executable. No new dependencies.\n\nThis build is for review only. It has not been published or promoted as canonical.\nWarnings remain real: CAD import or edits can fail. Inspect the model before use.\n'
notes=notes.replace('0.1.13-rc.26-download-review.1',VERSION)
(OUT/'REVIEW-NOTES.txt').write_text(notes,encoding='utf8');(DEST/'REVIEW-NOTES.txt').write_text(notes,encoding='utf8')
launcher='@echo off\r\ncd /d \"%~dp0\"\r\nstart \"\" /b Meshmelt.exe --data-dir \"%LOCALAPPDATA%'+chr(92)+'MeshToCAD'+chr(92)+VERSION+'\"\r\n'
(DEST/'Start-Meshmelt-Review.cmd').write_bytes(launcher.encode('ascii'))
print('Built private review runtime: '+str(exe),flush=True)
