"""Restore pinned 0.1.1 notices/sources for the unchanged dependency lockfiles."""
from pathlib import Path
import argparse,hashlib,json,shutil,zipfile

ROOT=Path(__file__).resolve().parents[2]

def main():
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('--sources',type=Path,required=True,help='Local published 0.1.1 third-party source ZIP')
    parser.add_argument('--folder',type=Path,default=ROOT/'dist/MeshToCAD')
    args=parser.parse_args()
    manifest=json.loads((ROOT/'docs/releases/0.1.1/release-manifest.json').read_text())
    record=next(x for x in manifest['artifacts'] if 'third-party-sources' in x['filename'])
    with args.sources.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
    if actual!=record['sha256']:raise ValueError('Source archive differs from the reviewed 0.1.1 release')
    if not (args.folder/'MeshToCAD.exe').is_file():raise FileNotFoundError('Build the executable first')
    with zipfile.ZipFile(args.sources) as archive:
        if archive.testzip() is not None:raise ValueError('Source archive CRC failure')
    materials=Path(__file__).with_name('release-materials')
    shutil.copytree(materials/'licenses',args.folder/'licenses',dirs_exist_ok=True)
    for name in ['THIRD-PARTY-MANIFEST.json','THIRD-PARTY-NOTICES.txt']:
        shutil.copy2(materials/name,args.folder/name)
    notices=args.folder/'THIRD-PARTY-NOTICES.txt'
    notices.write_text(notices.read_text(encoding='utf8').replace('Mesh to CAD 0.1.1 preliminary','Mesh to CAD 0.1.5 preliminary')+
                       '\nRelease 0.1.5 fixes common multipart 3MF import. Third-party versions, notices and source materials remain those reviewed for 0.1.1; the unchanged 0.1.1 source archive is included under its original name and hash.\n',encoding='utf8')
    dependency_manifest=args.folder/'THIRD-PARTY-MANIFEST.json'
    dependency_data=json.loads(dependency_manifest.read_text(encoding='utf8'))
    dependency_data['application_release']='0.1.5-preliminary'
    dependency_data['unchanged_third_party_source_release']='0.1.1-preliminary'
    dependency_manifest.write_text(json.dumps(dependency_data,indent=2),encoding='utf8')
    shutil.copy2(Path(__file__).with_name('README-portable.txt'),args.folder/'README.txt')
    output=ROOT/'artifacts/releases'/record['filename'];output.parent.mkdir(parents=True,exist_ok=True)
    if args.sources.resolve()!=output.resolve():shutil.copy2(args.sources,output)
    bundled=args.folder/'third-party-sources'/record['filename'];bundled.parent.mkdir(exist_ok=True)
    shutil.copy2(output,bundled)
    print(json.dumps({'source_sha256':actual,'source_archive':record['filename'],'folder':str(args.folder)}))

if __name__=='__main__':main()
