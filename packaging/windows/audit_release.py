"""Read-only portable redistribution audit; public application source is allowed."""
from __future__ import annotations
import argparse,hashlib,json,re,zipfile
from pathlib import Path
from PyInstaller.archive.readers import CArchiveReader

MODEL_SUFFIXES={'.stl','.obj','.3mf','.step','.stp','.3dm','.brep'}
SECRET=re.compile(rb'(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|sk-[A-Za-z0-9_-]{40,})(?![A-Za-z0-9_])|-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----')
RUNTIME_MODULES=('mesh2cad.freeform','mesh2cad.brep','mesh2cad.fit','mesh2cad.segment','mesh2cad.intersections','mesh2cad.shared_stock','recovery.smooth_dome','recovery.cad_export','recovery.smooth_primitives','recovery.smooth_dome','recovery.general_smooth','recovery.projected_graph','recovery.cad_export','recovery.smooth_primitives','recovery.smooth_dome','recovery.faceted','converter_app.desktop','converter_app.mesh_routes','recovery.browser_worker','recovery.convert',
                 'recovery.bolt_recovery','recovery.curve_consistency','recovery.reconstruction','recovery.radial_shell','recovery.radial_stitch','recovery.conforming','recovery.conforming_surfaces','recovery.portable_trims','recovery.mesh_intersections')


def digest(path):
    with Path(path).open('rb')as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def verify_sources(path):
    with zipfile.ZipFile(path)as archive:
        if archive.testzip()is not None:raise ValueError('Source archive CRC mismatch')
        rows=json.loads(archive.read('SOURCE-MANIFEST.json'))
        if not isinstance(rows,list)or not rows:raise ValueError('Empty source manifest')
        for row in rows:
            with archive.open('sources/'+row['file'])as source:
                actual=hashlib.file_digest(source,'sha256').hexdigest()
            if actual!=row['sha256']:raise ValueError('Upstream source checksum mismatch: '+row['file'])
        return rows


def content_failure(relative,payload,approved_models):
    path=Path(relative);parts=set(path.parts)
    if parts&{'mesh-jobs','.git','__pycache__'}or path.name in{'.env','.env.local','desktop-runtime.json'}:
        return 'private runtime/cache/credential file'
    if path.suffix.lower()in MODEL_SUFFIXES:
        if relative not in approved_models:return 'unapproved CAD input/candidate'
        if hashlib.sha256(payload).hexdigest()!=approved_models[relative]:return 'published sample hash mismatch'
    if path.suffix.lower()not in{'.zip','.png','.ttf','.woff','.woff2'}and SECRET.search(payload):return 'credential/private-key pattern'
    return None


def audit(folder):
    folder=Path(folder);failures=[];total=0;files=[]
    app=Path(__file__).resolve().parents[2]
    approved={('_internal/fixtures/mesh_recovery/'+name):digest(app/'fixtures/mesh_recovery'/name)
              for name in('Bolt_Test.stl','drilled-plate.stl','irregular-dome.stl')}
    for name in ("Lotus-Petal", "Twisted-Flower-Vase"):
        for suffix in (".stl", "-Reference.step"):
            sample = name + suffix
            approved["_internal/web/assets/samples/" + sample] = digest(
                app / "frontend/public/assets/samples" / sample
            )
    for path in sorted(folder.rglob('*')):
        if not path.is_file():continue
        relative=path.relative_to(folder).as_posix();files.append(relative);total+=path.stat().st_size
        # Archives are integrity-checked separately; no publication-name or
        # Cython/bytecode secrecy gate applies to the public source project.
        if path.suffix.lower()=='.zip':continue
        reason=content_failure(relative,path.read_bytes(),approved)
        if reason:failures.append({'file':relative,'reason':reason})
    required=('Meshmelt.exe','README.txt','THIRD-PARTY-MANIFEST.json','THIRD-PARTY-NOTICES.txt',
              'RECONSTRUCTION-DEPENDENCIES.json','licenses/MESH2CAD-MIT.txt')
    for name in required:
        if not(folder/name).is_file():failures.append({'file':name,'reason':'missing redistribution material'})
    archives=list((folder/'third-party-sources').glob('*.zip'));sources=[]
    if len(archives)!=1:failures.append({'reason':'exactly one expanded corresponding-source archive is required'})
    else:
        try:sources=verify_sources(archives[0])
        except (OSError,ValueError,KeyError,zipfile.BadZipFile)as exc:failures.append({'reason':'invalid corresponding sources','detail':str(exc)})
    if (folder/'_internal/casadi/libcasadi.dll').is_file():
        names={row.get('name','').lower()for row in sources}
        for name in('casadi','gcc','mingw-w64','mxe','dockcross'):
            if name not in names:failures.append({'reason':'new CasADi/runtime corresponding source missing','component':name})
        for name in('licenses/native/GCC-11.2.0/COPYING3','licenses/native/GCC-11.2.0/COPYING.RUNTIME',
                     'licenses/native/CasADi-3.8.2/LICENSE.txt','licenses/native/MinGW-w64-9.0.0/COPYING'):
            if not(folder/name).is_file():failures.append({'reason':'new runtime license missing','file':name})
    exe=folder/'Meshmelt.exe';module_kinds={}
    if exe.is_file():
        archive=CArchiveReader(str(exe));pure=archive.open_embedded_archive('PYZ.pyz')
        for module in RUNTIME_MODULES:
            parent,name=module.rsplit('.',1);matches=list((folder/'_internal'/Path(*parent.split('.'))).glob(name+'.*.pyd'))
            if len(matches)==1:module_kinds[module]='native extension'
            elif module in pure.toc:module_kinds[module]='Python archive'
            else:failures.append({'reason':'missing runtime module','module':module})
    return {'passed':not failures,'files':len(files),'unpacked_bytes':total,'executable_sha256':digest(exe)if exe.is_file()else None,
        'runtime_module_representations':module_kinds,'bundled_upstream_archives_verified':len(sources),
        'corresponding_source_archive':archives[0].name if len(archives)==1 else None,'failures':failures,
        'policy':'Public application source and attribution are allowed. Check runtime completeness, approved samples, credential patterns, notices and corresponding-source integrity.',
        'limits':'Packaging/content checks are evidence, not a legal opinion or a claim of secrecy.'}


if __name__=='__main__':
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('folder',type=Path);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();result=audit(args.folder);args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2))
    raise SystemExit(0 if result['passed']else 1)
