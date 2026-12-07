"""Create explicitly versioned immutable portable and source release artifacts."""
from pathlib import Path
import argparse,zipfile,hashlib,json,shutil


def digest(path):
    with Path(path).open('rb')as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def package(folder,sources,version,output):
    folder=Path(folder);sources=Path(sources);output=Path(output);output.mkdir(parents=True,exist_ok=True)
    if not(folder/'MeshToCAD.exe').is_file():raise FileNotFoundError('Portable executable missing')
    with zipfile.ZipFile(sources)as archive:
        if archive.testzip()is not None:raise ValueError('Corresponding-source archive CRC failed')
    bundled=folder/'third-party-sources'/sources.name;bundled.parent.mkdir(parents=True,exist_ok=True)
    if not bundled.exists():shutil.copy2(sources,bundled)
    if digest(bundled)!=digest(sources):raise ValueError('Bundled source archive differs from public companion')
    if list(bundled.parent.glob('*.zip'))!=[bundled]:raise ValueError('Remove superseded source archives from staging only')
    binary=output/f'MeshToCAD-{version}-preliminary-portable-Windows-x64.zip'
    manifest=output/f'release-manifest-{version}.json'
    if binary.exists()or manifest.exists():raise FileExistsError('Preserve immutable existing release artifacts')
    with zipfile.ZipFile(binary,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6)as archive:
        for path in sorted(folder.rglob('*')):
            if path.is_file():archive.write(path,'MeshToCAD/'+path.relative_to(folder).as_posix(),compress_type=zipfile.ZIP_STORED if path.suffix.lower()=='.zip'else zipfile.ZIP_DEFLATED)
    records=[{'filename':p.name,'path':p.name,'bytes':p.stat().st_size,'sha256':digest(p)}for p in(binary,sources)]
    result={'version':version+'-preliminary','platform':'Windows x64','executable_sha256':digest(folder/'MeshToCAD.exe'),'artifacts':records}
    manifest.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8');return result


if __name__=='__main__':
    app=Path(__file__).resolve().parents[2];parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('--folder',type=Path,required=True);parser.add_argument('--sources',type=Path,required=True)
    parser.add_argument('--version',required=True);parser.add_argument('--output',type=Path,default=app/'artifacts/releases')
    args=parser.parse_args();print(json.dumps(package(args.folder,args.sources,args.version,args.output),indent=2),flush=True)
