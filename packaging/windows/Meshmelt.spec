# PyInstaller build recipe. Native LGPL libraries remain separate/replaceable.
from pathlib import Path
import importlib.util
from PyInstaller.utils.hooks import collect_submodules, copy_metadata
root=Path(SPECPATH).resolve().parents[1]
site=Path(importlib.util.find_spec('OCP').origin).parent.parent
metadata=[]
for name in ('numpy','scipy','trimesh','networkx','libigl','cadquery-ocp','cadquery','fastapi','starlette','pydantic','uvicorn','python-multipart'):
    metadata+=copy_metadata(name)
datas=[(str(root/'recovery/helpers'),'recovery/helpers'),(str(root/'frontend/dist'),'web'),(str(root/'fixtures/mesh_recovery'),'fixtures/mesh_recovery'),
       (str(site/'cadquery_ocp.libs'),'cadquery_ocp.libs'),(str(site/'vtk.libs'),'vtk.libs'),
       (str(root/'LICENSES/MESH2CAD-MIT.txt'),'licenses/mesh2cad'),
       (str(root/'recovery/THREAD-APACHE-2.0.txt'),'licenses/cq_warehouse'),
       (str(root/'recovery/THREAD-NOTICE.txt'),'licenses/cq_warehouse')]+metadata
# Optional advisory checkpoints are not part of the public source checkout.
if (root/'recovery/models').is_dir():datas.append((str(root/'recovery/models'),'recovery/models'))
hidden=collect_submodules('OCP')+['igl.pyigl_core','uvicorn.logging','uvicorn.loops.asyncio','uvicorn.protocols.http.h11_impl','uvicorn.lifespan.on','scipy.spatial.transform._rotation_groups']
a=Analysis([str(root/'packaging/windows/desktop_entry.py')],pathex=[str(root),str(root)],
           binaries=[],datas=datas,hiddenimports=hidden,hookspath=[],hooksconfig={},
           excludes=['torch','matplotlib','PyQt5','PySide6','tkinter','PIL','igl.copyleft','igl.triangle','igl.embree','igl.cycodebase','igl.predicates','igl.spectra'],
           noarchive=False)
# Compiled extensions are optional. Public Python modules remain available
# when a fresh build has no native extension; no secrecy gate applies.
owned=[p for package in ('converter_app','recovery') for p in (root/package).rglob('*.py') if p.name != '__init__.py' and not p.name.startswith('test_')]
compiled=set()
for source in owned:
    module='.'.join(source.relative_to(root).with_suffix('').parts)
    parent=Path(*module.split('.')[:-1])
    matches=list((root/'build/native'/parent).glob(source.stem+'.*.pyd'))
    if len(matches)>1:raise RuntimeError('Ambiguous native module: '+module)
    if not matches:continue
    a.binaries.append(((parent/matches[0].name).as_posix(),str(matches[0]),'EXTENSION'))
    compiled.add(module)
a.pure=[entry for entry in a.pure if entry[0] not in compiled]
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='Meshmelt',debug=False,bootloader_ignore_signals=False,strip=False,upx=False,console=False,icon=str(root/'packaging/windows/assets/meshmelt.ico'),disable_windowed_traceback=True,version=str(root/'packaging/windows/version.txt'))
coll=COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='Meshmelt')
