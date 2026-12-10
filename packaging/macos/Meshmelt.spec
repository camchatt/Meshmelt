# PyInstaller build recipe for macOS arm64.
# Kept structurally parallel to packaging/windows/Meshmelt.spec; the differences
# are the .app bundle, .icns icon, native .so extensions, and mac wheel dylib layout.
from pathlib import Path
import importlib.util
from PyInstaller.utils.hooks import collect_submodules, copy_metadata
try:
    BUNDLE
except NameError:
    from PyInstaller.building.osx import BUNDLE

root = Path(SPECPATH).resolve().parents[1]
sp = Path(importlib.util.find_spec('OCP').origin).parent.parent

metadata = []
for name in ('numpy', 'scipy', 'trimesh', 'networkx', 'libigl', 'cadquery-ocp',
             'cadquery', 'fastapi', 'starlette', 'pydantic', 'uvicorn', 'python-multipart'):
    metadata += copy_metadata(name)

# On Windows the wheels ship cadquery_ocp.libs/ and vtk.libs/ next to site-packages.
# On macOS the same dylibs live inside OCP/.dylibs and vtkmodules/.dylibs, which
# PyInstaller's Mach-O analysis picks up via binaries; we only carry non-binary data.
datas = [
    (str(root / 'frontend/dist'), 'web'),
    (str(root / 'fixtures/mesh_recovery'), 'fixtures/mesh_recovery'),
    (str(root / 'LICENSES/MESH2CAD-MIT.txt'), 'licenses/mesh2cad'),
    (str(root / 'recovery/THREAD-APACHE-2.0.txt'), 'licenses/cq_warehouse'),
    (str(root / 'recovery/THREAD-NOTICE.txt'), 'licenses/cq_warehouse'),
] + metadata

hidden = collect_submodules('OCP') + [
    'igl.pyigl_core', 'uvicorn.logging', 'uvicorn.loops.asyncio',
    'uvicorn.protocols.http.h11_impl', 'uvicorn.lifespan.on',
    'scipy.spatial.transform._rotation_groups',
]

a = Analysis(
    [str(root / 'packaging/windows/desktop_entry.py')],
    pathex=[str(root), str(root)],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    excludes=['torch', 'matplotlib', 'PyQt5', 'PySide6', 'tkinter', 'PIL',
              'igl.copyleft', 'igl.triangle', 'igl.embree', 'igl.cycodebase',
              'igl.predicates', 'igl.spectra'],
    noarchive=False,
)

# Optional Cython extensions: on macOS setuptools emits .so instead of .pyd.
# If they were not compiled, the public Python modules are used as-is.
owned = [p for package in ('converter_app', 'recovery')
         for p in (root / package).rglob('*.py')
         if p.name != '__init__.py' and not p.name.startswith('test_')]
compiled = set()
for source in owned:
    module = '.'.join(source.relative_to(root).with_suffix('').parts)
    parent = Path(*module.split('.')[:-1])
    matches = list((root / 'build/native' / parent).glob(source.stem + '.*.so'))
    if len(matches) > 1:
        raise RuntimeError('Ambiguous native module: ' + module)
    if not matches:
        continue
    a.binaries.append(((parent / matches[0].name).as_posix(), str(matches[0]), 'EXTENSION'))
    compiled.add(module)
a.pure = [entry for entry in a.pure if entry[0] not in compiled]

pyz = PYZ(a.pure)
# No version= resource on macOS (Windows-only PE feature).
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name='Meshmelt',
    debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
    console=False, icon=str(root / 'packaging/macos/assets/meshmelt.icns'),
    disable_windowed_traceback=True,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='Meshmelt')
app = BUNDLE(
    coll,
    name='Meshmelt.app',
    icon=str(root / 'packaging/macos/assets/meshmelt.icns'),
    bundle_identifier='com.meshmelt.desktop',
)
