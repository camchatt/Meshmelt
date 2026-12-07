"""Create the immutable portable binary release and artifact manifest."""
from pathlib import Path
import zipfile,hashlib,json,os,shutil
root=Path(__file__).resolve().parents[2];folder=Path(os.environ.get('MESH_TO_CAD_PACKAGE_DIR',root/'dist/MeshToCAD'));out=root/'artifacts/releases';out.mkdir(parents=True,exist_ok=True)
assert (folder/'MeshToCAD.exe').is_file(), 'Portable executable missing'
source=out/'MeshToCAD-0.1.1-preliminary-third-party-sources.zip'
assert source.is_file(), 'Required third-party source archive missing'
with zipfile.ZipFile(source) as upstream:
 assert upstream.testzip() is None, 'Third-party archive failed integrity check'
bundled=folder/'third-party-sources'/source.name
bundled.parent.mkdir(parents=True,exist_ok=True)
shutil.copy2(source,bundled)
assert hashlib.sha256(bundled.read_bytes()).digest()==hashlib.sha256(source.read_bytes()).digest()
name='MeshToCAD-0.1.5-preliminary-portable-Windows-x64.zip';path=out/name
if path.exists():raise FileExistsError('Release artifact already exists; preserve immutable releases: '+str(path))
with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
 for file in sorted(folder.rglob('*')):
  if file.is_file():archive.write(file,"MeshToCAD/"+file.relative_to(folder).as_posix(),compress_type=zipfile.ZIP_STORED if file.suffix=='.zip' else zipfile.ZIP_DEFLATED)
records=[]
for file in (path,source):
 records.append({'filename':file.name,'path':str(file),'bytes':file.stat().st_size,'sha256':hashlib.sha256(file.read_bytes()).hexdigest()})
(out/'release-manifest.json').write_text(json.dumps({'version':'0.1.5-preliminary','platform':'Windows x64','third_party_source_release':'0.1.1-preliminary','artifacts':records},indent=2))
print(json.dumps(records,indent=2),flush=True)
