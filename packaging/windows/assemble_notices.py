"""Assemble redistribution notices and a separate corresponding-source archive."""
from pathlib import Path
import importlib.metadata as md
import sys,json,shutil,zipfile,tarfile,hashlib

ROOT=Path(__file__).resolve().parents[2]
import os
DIST=Path(os.environ.get('MESH_TO_CAD_PACKAGE_DIR',ROOT/'data/standalone-dist-final/MeshToCAD'))
SOURCES=ROOT/'data/standalone-sources'
RELEASE=ROOT/'artifacts/releases';RELEASE.mkdir(parents=True,exist_ok=True)
LICENSES=DIST/'licenses';LICENSES.mkdir(exist_ok=True)
manifest=[]
for distribution in md.distributions():
 name=distribution.metadata['Name'];version=distribution.version;written=[]
 for record in distribution.files or []:
  relative=str(record).replace('\\','/')
  base=Path(relative).name.lower()
  if not any(s in base for s in ('license','copying','notice','copyright')):continue
  source=Path(distribution.locate_file(record))
  if not source.is_file() or source.suffix.lower() in ('.py','.pyc','.pyd','.dll'):continue
  destination=LICENSES/'python'/name/relative.replace('../','parent/')
  destination.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,destination);written.append(str(destination.relative_to(DIST)))
 manifest.append({'name':name,'version':version,'license_expression':distribution.metadata.get('License-Expression'),'license_classifiers':[v for v in distribution.metadata.get_all('Classifier',[]) if 'License' in v],'license_files':written})
python_license=Path(sys.base_prefix)/'LICENSE.txt'
if python_license.is_file():shutil.copy2(python_license,LICENSES/'PYTHON-LICENSE.txt')
node=[]
for package in (ROOT/'frontend/node_modules').rglob('package.json'):
 try:data=json.loads(package.read_text(encoding='utf8'))
 except (ValueError,OSError):continue
 if not data.get('name') or not data.get('version'):continue
 files=[]
 for source in package.parent.iterdir():
  if source.is_file() and any(word in source.name.lower() for word in ['license','copying','notice']):
   destination=LICENSES/'javascript'/data['name'].replace('/','_')/source.name;destination.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,destination);files.append(str(destination.relative_to(DIST)))
 node.append({'name':data['name'],'version':data['version'],'license':data.get('license'),'license_files':files})
# Preserve native-library license texts with their exact source distribution.
for archive,names in {
 'OCCT-V7_8_1.zip':['OCCT-7_8_1/LICENSE_LGPL_21.txt','OCCT-7_8_1/OCCT_LGPL_EXCEPTION.txt'],
 'OCP-7.8.1.1.zip':['OCP-7.8.1.1/LICENSE'],
 'FreeImage3180.zip':['FreeImage/license-fi.txt','FreeImage/license-gplv2.txt','FreeImage/license-gplv3.txt'],
 'freetype-VER-2-12-1.zip':['freetype-VER-2-12-1/docs/FTL.TXT','freetype-VER-2-12-1/LICENSE.TXT']}.items():
 with zipfile.ZipFile(SOURCES/archive) as source:
  for name in names:
   target=LICENSES/'native'/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(source.read(name))
# Include all embedded FreeImage dependency copyright/license files as well.
with zipfile.ZipFile(SOURCES/'FreeImage3180.zip') as source:
 for name in source.namelist():
  if name.endswith('/'):continue
  base=Path(name).name.lower()
  if any(word in base for word in ('license','copying','copyright')) and not base.endswith(('.c','.h','.cpp')):
   target=LICENSES/'native'/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(source.read(name))
# Source archives contain license/build files for native transitive dependencies.
source_manifest=json.loads((SOURCES/'manifest.json').read_text())
(DIST/'THIRD-PARTY-MANIFEST.json').write_text(json.dumps({'python':manifest,'javascript':node,'source_archives':source_manifest,'libigl_scope':'Only igl.pyigl_core (MPL-2.0) is included. igl.copyleft, restricted triangle, embree and other optional module binaries are excluded.'},indent=2),encoding='utf8')
shutil.copy2(ROOT/'recovery/vendor/analytic_mesh2cad/LICENSE',LICENSES/'MESH2CAD-MIT.txt')
(DIST/'THIRD-PARTY-NOTICES.txt').write_text('''Mesh to CAD 0.1.0 preview - third-party notices

This package contains free/open-source components under their own licenses.
The licenses/ directory and THIRD-PARTY-MANIFEST.json preserve supplied notices.
Notices may include build dependencies or package-wide texts beyond the modules
actually used. The presence of a GPL license text in a source distribution does
not mean unused optional GPL binaries are included.

CAD kernel: Open CASCADE Technology 7.8.1, LGPL 2.1 plus OCCT exception.
Python bindings: OCP 7.8.1.1, Apache 2.0. Dynamic kernel libraries remain separate
and replaceable under _internal/cadquery_ocp.libs. No OCCT source was modified.

Geometry distance/parameterization: libigl core, MPL 2.0. Only pyigl_core.pyd is
included, not the optional GPL/copyleft/restricted modules. Source is unmodified.
Eigen 3.4.0 and nanobind 2.7.0 are included in the corresponding-source package.
FreeImage 3.18.0 uses its FreeImage Public License option; its source distribution
and bundled dependency license texts are supplied. FreeType 2.12.1 uses FTL.
VTK native support libraries use the VTK BSD license; Python VTK modules are not
included. NumPy/SciPy license files contain notices for their BLAS/runtime code.

Converter: gregfranco/mesh2cad, MIT, commit
3c504680364b7cde38c47695d22db71596660e99; original license included.
Python uses the PSF license. React/Three and other browser library notices are in
licenses/javascript. PyInstaller's bootloader exception permits application
redistribution; its supplied license texts are preserved.

Corresponding third-party source archive:
MeshToCAD-0.1.0-preview-third-party-sources.zip
It is supplied alongside this binary download at https://lab.camchatt.com.
The archive contains original upstream sources/build files, provenance URLs and
SHA-256 hashes. It does not publish the private Mesh to CAD repository.
You may exercise the modification/relinking and other rights granted by the
included third-party licenses. This application imposes no additional restriction
on those rights. Library replacement/rebuilding may require matching ABI/export
names used by the original upstream wheel build.
''',encoding='utf8')
SOURCE_NAME='MeshToCAD-0.1.0-preview-third-party-sources.zip'
if not (RELEASE/SOURCE_NAME).exists():
 with zipfile.ZipFile(RELEASE/SOURCE_NAME,'w',compression=zipfile.ZIP_STORED) as output:
  for item in source_manifest:
   if 'error' in item:raise RuntimeError(item)
   source=SOURCES/item['file'];assert hashlib.sha256(source.read_bytes()).hexdigest()==item['sha256'];output.write(source,'sources/'+source.name)
  output.writestr('SOURCE-MANIFEST.json',json.dumps(source_manifest,indent=2))
  output.writestr('README.txt','Original unmodified upstream source archives for the native CAD/geometry components distributed with Mesh to CAD 0.1.0 preview. Versions and hashes are in SOURCE-MANIFEST.json. OCCT 7.8.1 + LGPL exception; OCP Apache2; libigl MPL2 core only; Eigen MPL2; nanobind BSD; FreeImage FIPL and bundled component terms; FreeType FTL. This archive contains no private Mesh to CAD application repository. Build recipes are included in upstream source archives. Native libraries remain separate and replaceable in the binary download.\n')
print('Source archive',RELEASE/SOURCE_NAME,(RELEASE/SOURCE_NAME).stat().st_size)
print('Notices copied',len(manifest),'Python distributions',len(node),'JavaScript packages')
