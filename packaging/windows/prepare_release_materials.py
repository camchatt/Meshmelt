from pathlib import Path
import argparse,json,zipfile,tarfile,hashlib,shutil,re

ROOT=Path(__file__).resolve().parents[2]

def digest(path):
 with Path(path).open('rb')as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def prepare(folder,base,source_dir,output):
 folder=Path(folder);base=Path(base);source_dir=Path(source_dir);output=Path(output)
 if output.exists():raise FileExistsError('Preserve immutable existing source release')
 records=json.loads((ROOT/'packaging/windows/SOURCE-MANIFEST-0.1.10.json').read_text())
 with zipfile.ZipFile(base)as baseline:
  old=json.loads(baseline.read('SOURCE-MANIFEST.json'));old_files={x['file']for x in old}
  for row in records:
   if row['file']not in old_files and digest(source_dir/row['file'])!=row['sha256']:raise ValueError('New source hash mismatch: '+row['file'])
  output.parent.mkdir(parents=True,exist_ok=True)
  with zipfile.ZipFile(output,'x',compression=zipfile.ZIP_STORED)as target:
   for item in baseline.infolist():
    if item.is_dir()or item.filename in{'SOURCE-MANIFEST.json','README.txt'}:continue
    with baseline.open(item)as src,target.open(item.filename,'w')as dst:shutil.copyfileobj(src,dst,1024*1024)
   for row in records:
    if row['file']not in old_files:target.write(source_dir/row['file'],'sources/'+row['file'])
   target.writestr('SOURCE-MANIFEST.json',json.dumps(records,indent=2))
   target.writestr('README.txt','Meshmelt 0.1.10 corresponding third-party sources. All 0.1.1 upstream archives/build records are retained once, with new CasADi 3.8.2, CadQuery 2.6.1, NLopt 2.11, GCC 11.2, MinGW-w64 9.0 and pinned MXE/dockcross build recipes. The application does not modify those native libraries. GCC/MinGW source hashes match the exact pinned MXE recipes. See SOURCE-MANIFEST.json and the binary release notices. No user CAD, local runtime or credentials are included. Application source is public at https://github.com/camchatt/mesh-to-cad.\n')
 def extract_tar(archive,selected,destination):
  pending=set(selected)
  with tarfile.open(archive,'r|*')as source:
   for item in source:
    if item.name not in pending:continue
    path=destination/selected[item.name];path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(source.extractfile(item).read());pending.remove(item.name)
    if not pending:break
  if pending:raise ValueError('Missing source license files: '+str(pending))
 extract_tar(source_dir/'gcc-11.2.0.tar.xz',{'gcc-11.2.0/COPYING3':'COPYING3','gcc-11.2.0/COPYING.RUNTIME':'COPYING.RUNTIME'},folder/'licenses/native/GCC-11.2.0')
 extract_tar(source_dir/'mingw-w64-v9.0.0.tar.bz2',{'mingw-w64-v9.0.0/COPYING':'COPYING'},folder/'licenses/native/MinGW-w64-9.0.0')
 extract_tar(source_dir/'casadi-3.8.2.tar.gz',{'casadi-3.8.2/LICENSE.txt':'LICENSE.txt'},folder/'licenses/native/CasADi-3.8.2')
 bundled=folder/'third-party-sources'/output.name;bundled.parent.mkdir(exist_ok=True);shutil.copy2(output,bundled)
 metadata=json.loads((folder/'THIRD-PARTY-MANIFEST.json').read_text(encoding='utf-8'))
 metadata.pop('unchanged_third_party_source_release',None);metadata['application_release']='0.1.10-preliminary';metadata['source_release']='0.1.10-preliminary'
 metadata['corresponding_source_archive']=output.name;metadata['source_archives']=records
 metadata['reconstruction_dependencies']=json.loads((folder/'RECONSTRUCTION-DEPENDENCIES.json').read_text(encoding='utf-8'))
 (folder/'THIRD-PARTY-MANIFEST.json').write_text(json.dumps(metadata,indent=2)+'\n',encoding='utf-8')
 text=(ROOT/'packaging/windows/release-materials/THIRD-PARTY-NOTICES.txt').read_text(encoding='utf-8')
 text=text.replace('Meshmelt 0.1.1 preliminary','Meshmelt 0.1.10 preliminary').replace('Meshmelt-0.1.1-preliminary-third-party-sources.zip',output.name)
 text=text.replace('VTK native support libraries use the VTK BSD license; Python VTK modules are not\nincluded.','VTK native libraries and the bundled Python VTK modules use the VTK BSD license.')
 text+='\nNew reconstruction dependencies are listed in RECONSTRUCTION-DEPENDENCIES.json with their preserved license files in licenses/reconstruction-dependencies. CadQuery 2.6.1 is Apache-2.0; CasADi 3.8.2 is LGPL-3.0-or-later; NLopt 2.11 is MIT. The shipped CasADi set is _casadi.pyd, libcasadi.dll and its GCC/MinGW runtime DLLs; solver-plugin DLLs are not bundled.\n\nThe CasADi wheel uses GCC 11.2.0 and MinGW-w64 9.0.0, identified in the actual DLLs. GCC runtime libraries are GPLv3 with the GCC Runtime Library Exception 3.1; winpthreads uses its MinGW-w64 license terms. Sources and exact MXE/dockcross build recipes are added to the expanded source companion; hashes match pinned MXE source recipes. See licenses/native/GCC-11.2.0, licenses/native/MinGW-w64-9.0.0 and licenses/native/CasADi-3.8.2. Dynamic libraries remain separate and replaceable under _internal. There is no additional restriction on debugging/replacement rights granted by their licenses.\n\nApplication source is available at https://github.com/camchatt/mesh-to-cad. Its application-wide licensing status does not restrict separate third-party terms. Source/debug content or public attribution is not prohibited by this release audit.\n'
 (folder/'THIRD-PARTY-NOTICES.txt').write_text(text,encoding='utf-8')
 shutil.copy2(ROOT/'packaging/windows/README-portable.txt',folder/'README.txt')
 shutil.copy2(ROOT/'LICENSE.md',folder/'APPLICATION-SOURCE-LICENSE.md')
 return {'source_archive':output.name,'bytes':output.stat().st_size,'sha256':digest(output),'upstream_archives':len(records)}

if __name__=='__main__':
 p=argparse.ArgumentParser(__doc__);p.add_argument('--folder',type=Path,required=True);p.add_argument('--base-sources',type=Path,required=True);p.add_argument('--source-dir',type=Path,required=True);p.add_argument('--output-sources',type=Path,required=True)
 a=p.parse_args();print(json.dumps(prepare(a.folder,a.base_sources,a.source_dir,a.output_sources),indent=2),flush=True)
