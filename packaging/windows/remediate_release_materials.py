"""Assemble release-specific notices and complete the identified source gaps."""
from pathlib import Path
import json,hashlib,shutil,zipfile,tarfile,pefile
ROOT=Path(__file__).resolve().parents[2];DIST=ROOT/'dist/MeshToCAD'
BASE=ROOT.parent/'windows';PROOF=ROOT/'validation/release-provenance';DOWNLOADS=PROOF/'downloads'
RELEASE=ROOT/'artifacts/releases';RELEASE.mkdir(parents=True,exist_ok=True)
SOURCE_NAME='MeshToCAD-0.1.1-preliminary-third-party-sources.zip'
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def text_hash(path):return next(hashlib.sha256(s.get_data()).hexdigest() for s in pefile.PE(str(path)).sections if s.Name.startswith(b'.text'))
fiber=DOWNLOADS/'react-three-fiber-9.7.0-LICENSE'
sample_license=fiber.read_text().replace('Copyright (c) 2019-2025 Poimandres','Copyright (c) 2026 MeshToCAD contributors')
(ROOT/'fixtures/mesh_recovery/LICENSE.txt').write_text(sample_license)
shutil.copytree(BASE/'licenses',DIST/'licenses',dirs_exist_ok=True)
for name in ('THREAD-APACHE-2.0.txt','THREAD-NOTICE.txt'):
 target=DIST/'licenses/cq_warehouse'/name;target.parent.mkdir(exist_ok=True);shutil.copy2(ROOT/'recovery'/name,target)
target=DIST/'licenses/javascript/@react-three_fiber/LICENSE';target.parent.mkdir(exist_ok=True);shutil.copy2(fiber,target)
libraw=PROOF/'conda-libraw';raw=next((DIST/'_internal/cadquery_ocp.libs').glob('raw-*'))
code=text_hash(raw);assert code==text_hash(libraw/'Library/bin/raw.dll'),'LibRaw binary code does not match recipe package'
provenance={'library':'LibRaw 0.21.3','upstream_package':'conda-forge/win-64/libraw-0.21.3-h0f5434b_0.conda',
 'package_sha256':digest(DOWNLOADS/'libraw-0.21.3-h0f5434b_0.conda'),'bundled_dll':raw.name,'bundled_dll_sha256':digest(raw),
 'bundled_and_original_PE_text_sha256':code,'comparison':'Executable .text section matches byte for byte; delvewheel renames imported DLL dependencies in wheel packaging.',
 'license_choice':'LGPL-2.1-only, matching the binary package license','recipe':'build-provenance/libraw/info/recipe/meta.yaml',
 'ocp_build_recipe':'ocp-build-system commit 473331b00f8d64ae1a728eb657f34a4dc88e85cf, release-date workflow for OCP 7.8.1.1; includes upstream OCCT patches.'}
native=DIST/'licenses/native/LibRaw-0.21.3';native.mkdir(exist_ok=True)
shutil.copy2(libraw/'info/licenses/libraw/LICENSE.LGPL',native/'LICENSE.LGPL')
(native/'PROVENANCE.json').write_text(json.dumps(provenance,indent=2))
manifest=json.loads((BASE/'THIRD-PARTY-MANIFEST.json').read_text())
for entry in manifest['javascript']:
 if entry['name']=='@react-three/fiber':entry['license_files']=['licenses/javascript/@react-three_fiber/LICENSE']
 if entry['name'] in ('maath','stats-gl','draco3d','@mediapipe/tasks-vision'):
  entry['included_in_frontend_bundle']=False;entry['inclusion_evidence']='Release Vite sourcemap module inventory, retained in private release validation.'
extra_names=['LibRaw-0.21.3-github.tar.gz','LibRaw-cmake-eb98e4325aef2ce85d2eb031c2ff18640ca616d3.tar.gz','ocp-build-system-473331b00f8d64ae1a728eb657f34a4dc88e85cf.zip']
records=json.loads((PROOF/'downloads.json').read_text());extra=[r for r in records if r['file'] in extra_names]
assert {r['file'] for r in extra}==set(extra_names)
assert digest(DOWNLOADS/extra_names[0])=='dc3d8b54e333d9d5441336049db255d14b27f19bd326a306cf5aea866806780a'
assert digest(DOWNLOADS/extra_names[1])=='3cd218bf6d1254de86e27269541277fbfc5bae57a9002ce0b46fbe2a97088b43'
old_source=BASE/'third-party-sources/MeshToCAD-0.1.0-preview-third-party-sources.zip'
with zipfile.ZipFile(old_source) as old,zipfile.ZipFile(RELEASE/SOURCE_NAME,'w',zipfile.ZIP_STORED) as out:
 sources=json.loads(old.read('SOURCE-MANIFEST.json'))+extra
 for entry in old.infolist():
  if entry.filename not in ('SOURCE-MANIFEST.json','README.txt'):out.writestr(entry,old.read(entry))
 for record in extra:out.write(DOWNLOADS/record['file'],'sources/'+record['file'])
 for path in (libraw/'info').rglob('*'):
  if path.is_file():out.write(path,'build-provenance/libraw/'+path.relative_to(libraw).as_posix())
 out.writestr('build-provenance/LibRaw-binary-match.json',json.dumps(provenance,indent=2))
 out.write(ROOT/'packaging/windows/generate_owned_sample.py','owned-sample/generate_owned_sample.py')
 out.write(ROOT/'fixtures/mesh_recovery/LICENSE.txt','owned-sample/LICENSE.txt')
 out.write(ROOT/'fixtures/mesh_recovery/SAMPLE-PROVENANCE.json','owned-sample/SAMPLE-PROVENANCE.json')
 out.writestr('SOURCE-MANIFEST.json',json.dumps(sources,indent=2))
 out.writestr('README.txt','MeshToCAD 0.1.1 preliminary source materials. Includes original upstream archives plus release-matched OCP build recipes/OCCT patches, exact LibRaw sources and CMake build files and its binary-matched conda recipe. LibRaw is provided under LGPL-2.1-only. Native libraries remain separate/replaceable. The originally authored sample generator is MIT licensed. See each archive for its component terms. No project-private application source is included.\n')
manifest['source_archives']=sources;manifest['native_build_provenance']=provenance
(DIST/'THIRD-PARTY-MANIFEST.json').write_text(json.dumps(manifest,indent=2))
notices=(BASE/'THIRD-PARTY-NOTICES.txt').read_text().replace('0.1.0 preview','0.1.1 preliminary').replace('0.1.0-preview-third-party-sources','0.1.1-preliminary-third-party-sources').replace('No OCCT source was modified.','No additional OCCT changes were made by this application. The upstream wheel build recipes and OCCT patches are included in the source archive.')
notices+='\nLibRaw 0.21.3: LGPL-2.1-only. Exact source, LibRaw-cmake build files, binary-matched conda recipe/configuration and license are supplied in the source archive; see licenses/native/LibRaw-0.21.3.\nBrowser: @react-three/fiber 9.7.0, MIT, Copyright 2019-2025 Poimandres; exact notice in licenses/javascript/@react-three_fiber/LICENSE.\nOriginal drilled-plate sample: Copyright 2026 MeshToCAD contributors, MIT. See fixtures/mesh_recovery sample provenance and included source generator. The unverified Plane Radar model is not included.\nMeasured-thread construction adapts cq_warehouse (Copyright 2021 Gumyr, Apache-2.0). Modified 2026; attribution and license in licenses/cq_warehouse.\n'
(DIST/'THIRD-PARTY-NOTICES.txt').write_text(notices)
shutil.copy2(ROOT/'packaging/windows/README-portable.txt',DIST/'README.txt')
bundled=DIST/'third-party-sources';bundled.mkdir(exist_ok=True)
for path in bundled.glob('*.zip'):path.unlink()
shutil.copy2(RELEASE/SOURCE_NAME,bundled/SOURCE_NAME)
shutil.copytree(ROOT/'fixtures/mesh_recovery',DIST/'_internal/fixtures/mesh_recovery',dirs_exist_ok=True)
old_radar=DIST/'_internal/fixtures/mesh_recovery/radar-body.stl'
if old_radar.exists():old_radar.unlink()
print(json.dumps({'source_archive':str(RELEASE/SOURCE_NAME),'source_bytes':(RELEASE/SOURCE_NAME).stat().st_size,'libraw_match':provenance,'source_archives':len(sources)},indent=2))
