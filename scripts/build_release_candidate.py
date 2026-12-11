"""Freeze and build a private, immutable portable candidate; never publishes."""
from pathlib import Path
import argparse,datetime,hashlib,importlib.util,json,os,re,shutil,subprocess,sys,zipfile
ROOT=Path(__file__).resolve().parents[1]

def digest(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def stamp_snapshot_version(snapshot,version):
    """Keep runtime and Windows metadata aligned with the immutable candidate name."""
    parsed=re.fullmatch(r'(\d+)\.(\d+)\.(\d+)(?:-rc\.\d+)?',version)
    if not parsed:raise ValueError('Expected semantic version, optionally followed by -rc.N')
    runtime=snapshot/'converter_app/desktop.py'
    text,count=re.subn(r'^VERSION=.*$',lambda _:f'VERSION={version!r}',runtime.read_text(encoding='utf-8'),flags=re.MULTILINE)
    if count!=1:raise ValueError('Expected one desktop version declaration')
    runtime.write_text(text,encoding='utf-8')
    resource=snapshot/'packaging/windows/version.txt'
    numbers=tuple(map(int,parsed.groups()))+(0,)
    text,count=re.subn(r'(filevers|prodvers)=\([^)]*\)',lambda m:f'{m.group(1)}={numbers!r}',resource.read_text(encoding='utf-8'))
    if count!=2:raise ValueError('Expected Windows numeric version fields')
    text,count=re.subn(r"StringStruct\('(FileVersion|ProductVersion)','[^']*'\)",lambda m:f"StringStruct('{m.group(1)}','{version}')",text)
    if count!=2:raise ValueError('Expected Windows display version fields')
    resource.write_text(text,encoding='utf-8')


def main():
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('--version',default='0.1.13-rc.1')
    parser.add_argument('--output',type=Path)
    parser.add_argument('--python',type=Path,help='Meshmelt-owned build interpreter')
    parser.add_argument('--materials-from',type=Path,help='Existing reviewed redistribution materials')
    args=parser.parse_args();output=(args.output or ROOT.parent/'releases'/args.version).resolve()
    if output.exists():raise FileExistsError('Use a fresh candidate directory; existing candidates are immutable')
    output.mkdir(parents=True);snapshot=output/'source'
    def ignore(directory,names):
        excluded={name for name in names if name in {'.git','.venv','node_modules','__pycache__','data','build','artifacts','.pytest_cache'} or name.startswith('.env') or name.endswith(('.pyc','.pyo','.log','.tsbuildinfo'))}
        if Path(directory).name=='website':excluded.add('downloads')
        if Path(directory).resolve()==ROOT:excluded.add('dist')
        return excluded
    shutil.copytree(ROOT,snapshot,ignore=ignore)
    stamp_snapshot_version(snapshot,args.version)
    source_files={p.relative_to(snapshot).as_posix():digest(p) for p in sorted(snapshot.rglob('*')) if p.is_file()}
    lock=ROOT/'packaging/windows/requirements-build.lock.txt'
    manifest={'version':args.version,'status':'building_private_candidate','source_files':source_files,
              'dependency_lock_sha256':digest(lock),'public_release_unchanged':True,
              'created_at':datetime.datetime.now(datetime.timezone.utc).isoformat()}
    (output/'candidate-manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    environment=os.environ.copy();environment.pop('PYTHONPATH',None);environment.pop('PYTHONHOME',None)
    python=(args.python or ROOT/'.venv/Scripts/python.exe').resolve()
    if not python.is_file():raise FileNotFoundError('Meshmelt-owned build environment missing')
    command=[str(python),'-m','PyInstaller','--noconfirm','--distpath',str(output/'portable'),
             '--workpath',str(output/'build'),str(snapshot/'packaging/windows/Meshmelt.spec')]
    with (output/'build.log').open('wb') as log:
        subprocess.run(command,cwd=snapshot,env=environment,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=1200,
                       creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    portable=output/'portable/Meshmelt';prior=(args.materials_from or ROOT/'dist/Meshmelt').resolve()
    for name in ('licenses','third-party-sources','brand'):
        if (prior/name).is_dir():shutil.copytree(prior/name,portable/name,dirs_exist_ok=True)
    for name in ('APPLICATION-SOURCE-LICENSE.md','THIRD-PARTY-MANIFEST.json','THIRD-PARTY-NOTICES.txt','RECONSTRUCTION-DEPENDENCIES.json'):
        if (prior/name).is_file():shutil.copy2(prior/name,portable/name)
    shutil.copy2(snapshot/'docs/CAPABILITIES-AND-LIMITS.md',portable/'CAPABILITIES-AND-LIMITS.md')
    shutil.copy2(snapshot/'docs/release-readiness/STATUS.md',portable/'RELEASE-READINESS.md')
    (portable/'README.txt').write_text('Meshmelt '+args.version+' preview build.\nExtract the entire folder and run Meshmelt.exe.\nExperimental mesh-to-editable-CAD conversion. Check the result before use.\nOriginal uploads stay local; no cloud/AI provider is required.\nSee RELEASE-NOTES.md for this build.\n',encoding='utf-8')
    (portable/'RELEASE-NOTES.md').write_text('# '+args.version+' preview\n\nA local tool for turning meshes into CAD geometry you can edit. This build adds faster geometry checks and source-crossing reports while retaining the existing portable STEP reconstruction. Original uploads stay unchanged.\n\nCheck the result before use. Some surfaces retain mesh facets, and individual fillets or cuts can fail. Non-self-intersecting inputs are required; detected crossings are reported before conversion. No original feature history is recovered.\n',encoding='utf-8')
    source_zip=output/('Meshmelt-'+args.version+'-source.zip')
    with zipfile.ZipFile(source_zip,'x',zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
        for file in sorted(snapshot.rglob('*')):
            if file.is_file():archive.write(file,'Meshmelt-source/'+file.relative_to(snapshot).as_posix())
    companions=list((portable/'third-party-sources').glob('*.zip'))
    if len(companions)!=1:raise RuntimeError('Expected exactly one retained corresponding-source companion')
    companion=output/companions[0].name;shutil.copy2(companions[0],companion)
    spec=importlib.util.spec_from_file_location('candidate_package',snapshot/'packaging/windows/package_release.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    package=module.package(portable,companion,args.version,output)
    manifest.update(status='built_pending_qualification',portable=str(portable),executable_sha256=digest(portable/'Meshmelt.exe'),
                    application_source={'filename':source_zip.name,'sha256':digest(source_zip)},package=package)
    (output/'candidate-manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print(json.dumps({'candidate':str(output),'executable':str(portable/'Meshmelt.exe'),'status':manifest['status']},indent=2),flush=True)

if __name__=='__main__':main()
