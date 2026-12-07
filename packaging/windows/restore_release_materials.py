"""Restore 0.1.10 release notices/sources from an explicit pinned local ZIP."""
from pathlib import Path
import argparse,hashlib,json,zipfile,shutil
ROOT=Path(__file__).resolve().parents[2]

def digest(path):
 with Path(path).open('rb')as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def restore(archive,folder):
 archive=Path(archive);folder=Path(folder);manifest=json.loads((ROOT/'docs/releases/0.1.10/release-manifest.json').read_text())
 expected=next(x for x in manifest['artifacts']if 'portable-Windows' in x['filename'])
 if digest(archive)!=expected['sha256']:raise ValueError('Portable archive differs from the pinned 0.1.10 release')
 for name,sha in manifest['dependency_lock_sha256'].items():
  if digest(ROOT/name)!=sha:raise ValueError('Dependency lock changed; a new redistribution review is required: '+name)
 if not(folder/'MeshToCAD.exe').is_file():raise FileNotFoundError('Build the application before restoring notices')
 source_record=next(x for x in manifest['artifacts']if 'third-party-sources' in x['filename'])
 with zipfile.ZipFile(archive)as z:
  for item in z.infolist():
   prefix='MeshToCAD/'
   if item.is_dir()or not item.filename.startswith(prefix):continue
   relative=item.filename[len(prefix):]
   selected=relative.startswith(('licenses/','third-party-sources/'))or relative in{'THIRD-PARTY-MANIFEST.json','THIRD-PARTY-NOTICES.txt','RECONSTRUCTION-DEPENDENCIES.json','APPLICATION-SOURCE-LICENSE.md'}
   if not selected:continue
   target=(folder/relative).resolve()
   if not target.is_relative_to(folder.resolve()):raise ValueError('Unsafe release archive path')
   target.parent.mkdir(parents=True,exist_ok=True)
   with z.open(item)as src,target.open('wb')as dst:shutil.copyfileobj(src,dst,1024*1024)
 source=folder/'third-party-sources'/source_record['filename']
 if digest(source)!=source_record['sha256']:raise ValueError('Restored corresponding-source hash mismatch')
 shutil.copy2(ROOT/'packaging/windows/README-portable.txt',folder/'README.txt')
 return {'application_release':'0.1.10-preliminary','source_archive':source.name,'source_sha256':digest(source),'fresh_executable_preserved':True}

if __name__=='__main__':
 p=argparse.ArgumentParser(__doc__);p.add_argument('--archive',type=Path,required=True,help='Local immutable MeshToCAD-0.1.10-preliminary-portable-Windows-x64.zip');p.add_argument('--folder',type=Path,default=ROOT/'dist/MeshToCAD')
 a=p.parse_args();print(json.dumps(restore(a.archive,a.folder),indent=2))
