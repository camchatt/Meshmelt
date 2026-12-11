"""Reduce construction cost while retaining the full mesh for validation."""
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import contextmanager

import numpy as np
import trimesh

from .mesh_intersections import nonadjacent_crossings
from .mesh_repair import _indexed, inspect_mesh


@contextmanager
def fitting_mesh(source, mesh, output, budget, emit):
    """Yield the fit input and a report, leaving the validation source intact."""
    if len(mesh.faces) <= budget:
        yield source, None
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
            report = {'source_triangles': len(mesh.faces), 'fit_triangles': len(candidate.faces),
                      'validation_reference': 'full-resolution working mesh'}
            emit('prepare_fit_mesh', f'Fitting {len(candidate.faces):,} triangles; validation uses all {len(mesh.faces):,}')
            yield proxy, report
            return
    raise ValueError(f'Could not prepare a watertight fit mesh within the {budget:,}-triangle fitting budget.')
