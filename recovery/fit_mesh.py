"""Reduce construction cost while retaining the full mesh for validation."""
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import contextmanager
from contextvars import ContextVar
import copy,shutil,hashlib

import numpy as np
import trimesh

from .mesh_intersections import nonadjacent_crossings
from .mesh_repair import _indexed, inspect_mesh

_FIT_CACHE=ContextVar('meshmelt_fit_mesh_cache',default=None)


def _digest(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


@contextmanager
def fitting_mesh_cache(output):
    """Keep validated fit copies alive only for this conversion and its fallback."""
    if _FIT_CACHE.get() is not None:
        yield
        return
    parent=Path(output).parent;parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(prefix='fit-cache-',dir=parent) as directory:
        token=_FIT_CACHE.set({'directory':Path(directory),'entries':[]})
        try:yield
        finally:_FIT_CACHE.reset(token)


def _cached_fit(source,budget):
    cache=_FIT_CACHE.get()
    if cache is None:return None
    source_sha=_digest(source)
    entries=[e for e in cache['entries'] if e['source_sha256']==source_sha
             and e['report']['fit_triangles']<=budget and e['path'].is_file()]
    for entry in sorted(entries,key=lambda e:-e['report']['fit_triangles']):
        if _digest(entry['path'])==entry['report']['fit_sha256']:
            report=copy.deepcopy(entry['report']);report['reused_validated_fit_mesh']=True
            return entry['path'],report
    return None


def _save_fit(source,proxy,report):
    cache=_FIT_CACHE.get()
    if cache is None:return
    path=cache['directory']/f"fit-{len(cache['entries'])}.stl"
    shutil.copyfile(proxy,path)
    cache['entries'].append({'source_sha256':report['source_sha256'],'path':path,'report':copy.deepcopy(report)})


@contextmanager
def fitting_mesh(source, mesh, output, budget, emit):
    """Yield the fit input and a report, leaving the validation source intact."""
    if len(mesh.faces) <= budget:
        yield source, None
        return

    cached=_cached_fit(source,budget)
    if cached is not None:
        emit('prepare_fit_mesh',f"Reusing {cached[1]['fit_triangles']:,} validated fitting triangles; full mesh remains the validation reference")
        yield cached
        return

    from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray, vtk_to_numpy
    from vtkmodules.vtkCommonCore import vtkPoints
    from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData
    from vtkmodules.vtkFiltersCore import vtkQuadricDecimation

    emit('prepare_fit_mesh', f'Preparing a lighter fit mesh from {len(mesh.faces):,} triangles')
    points = vtkPoints()
    points.SetData(numpy_to_vtk(np.asarray(mesh.vertices), deep=True))
    faces = np.asarray(mesh.faces, dtype=np.int64)
    cells = vtkCellArray()
    offsets = np.arange(0, 3 * (len(faces) + 1), 3, dtype=np.int64)
    cells.SetData(numpy_to_vtkIdTypeArray(offsets, deep=True),
                  numpy_to_vtkIdTypeArray(faces.ravel(), deep=True))
    data = vtkPolyData()
    data.SetPoints(points)
    data.SetPolys(cells)
    reducer = vtkQuadricDecimation()
    reducer.SetInputData(data)
    reducer.VolumePreservationOn()
    health = inspect_mesh(mesh)
    topology = mesh.euler_number, health['components']
    if not health['watertight']:
        raise ValueError('Automatic fit-mesh reduction requires a watertight working mesh.')

    with TemporaryDirectory(prefix='fit-mesh-', dir=Path(output).parent) as scratch:
        proxy = Path(scratch) / 'fit.stl'
        for target in (budget - 2, int(budget * .98), int(budget * .94)):
            reducer.SetTargetReduction(1 - target / len(mesh.faces))
            reducer.Update()
            reduced = reducer.GetOutput()
            if not 0 < reduced.GetNumberOfPolys() <= budget:
                continue
            vertices = vtk_to_numpy(reduced.GetPoints().GetData()).astype(np.float32)
            triangles = vtk_to_numpy(reduced.GetPolys().GetConnectivityArray()).reshape(-1, 3)
            candidate = _indexed(trimesh.Trimesh(vertices, triangles, process=False))
            audit = inspect_mesh(candidate)
            if not audit['watertight'] or (candidate.euler_number, audit['components']) != topology:
                continue
            crossings = nonadjacent_crossings(candidate, max_hits=16, progress=emit)
            proxy.write_bytes(candidate.export(file_type='stl'))
            if crossings['hits']:
                from .crossing_repair import relax_crossings

                repaired = proxy.with_name('repaired-fit.stl')
                result = relax_crossings(proxy, crossings, repaired, proxy.with_suffix('.json'), emit)
                if result is None:
                    continue
                repaired.replace(proxy)
            # Recheck the serialized working copy, including a crossing repair.
            candidate=_indexed(trimesh.load(proxy,force='mesh',process=False))
            audit=inspect_mesh(candidate)
            if not audit['watertight'] or (candidate.euler_number,audit['components'])!=topology:
                continue
            report = {'source_triangles': len(mesh.faces), 'fit_triangles': len(candidate.faces),
                      'source_sha256':_digest(source),'fit_sha256':_digest(proxy),
                      'source_euler_characteristic':int(mesh.euler_number),
                      'fit_euler_characteristic':int(candidate.euler_number),
                      'source_components':health['components'],'fit_components':audit['components'],
                      'topology_preserved':True,'reused_validated_fit_mesh':False,
                      'validation_reference': 'full-resolution working mesh'}
            _save_fit(source,proxy,report)
            emit('prepare_fit_mesh', f'Fitting {len(candidate.faces):,} triangles; validation uses all {len(mesh.faces):,}')
            yield proxy, report
            return
    raise ValueError(f'Could not prepare a watertight fit mesh within the {budget:,}-triangle fitting budget.')
