"""Build and verify repaired working copies before CAD fitting."""
from pathlib import Path
from shutil import copyfile

import numpy as np
import trimesh

from .mesh_intersections import check_source_file, nonadjacent_crossings
from .mesh_repair import _indexed, inspect_mesh


def relax_crossings(source, initial_check, candidate_path, report_path, progress):
    """Return a validated working STL report, or leave the source untouched."""
    from scipy.sparse import csr_matrix, diags

    # A capped diagnostic cannot tell us all the regions requiring repair.
    if not initial_check.get('exhausted_nonadjacent_pairs'):
        return None
    mesh = _indexed(trimesh.load(str(source), force='mesh', process=False))
    vertices = np.asarray(mesh.vertices)
    faces = np.asarray(mesh.faces)
    affected_faces = np.array([hit['triangles'] for hit in initial_check['hits']]).ravel()
    affected = np.unique(faces[affected_faces])
    a, b = mesh.edges_unique.T
    adjacency = csr_matrix((np.ones(2 * len(a)), (np.r_[a, b], np.r_[b, a])),
                           shape=(len(vertices), len(vertices)))
    degree = np.asarray(adjacency.sum(axis=1)).ravel()
    mean = diags(1 / np.maximum(degree, 1)) @ adjacency
    influence = np.zeros(len(vertices))
    influence[affected] = 1
    for weight in (.7, .35, .15):
        neighbors = (adjacency @ (influence > 0)) > 0
        influence[neighbors & (influence == 0)] = weight

    diagonal = np.linalg.norm(np.ptp(vertices, axis=0))
    limit = min(.1, .002 * diagonal)
    working = vertices.copy()
    for iterations in (3, 9, 22):
        for _ in range(iterations):
            working += .42 * influence[:, None] * (mean @ working - working)
            delta = working - vertices
            distance = np.linalg.norm(delta, axis=1)
            working = vertices + delta * np.minimum(1, limit / np.maximum(distance, 1e-30))[:, None]
        # STL stores float32 coordinates. Check crossings after that rounding.
        rounded = working.astype(np.float32).astype(np.float64)
        candidate = trimesh.Trimesh(rounded, faces, process=False)
        trial = nonadjacent_crossings(candidate, max_hits=1)
        if trial['hits']:
            continue
        candidate_path.write_bytes(candidate.export(file_type='stl'))
        actual = _indexed(trimesh.load(str(candidate_path), force='mesh', process=False))
        health = inspect_mesh(actual)
        if not health['watertight'] or len(actual.vertices) != len(vertices):
            return None
        check = check_source_file(candidate_path, report_path, progress)
        if not check['passed']:
            return None
        displacement = np.linalg.norm(rounded - vertices, axis=1)
        operation = {
            'operation': 'relax_crossing_neighborhoods',
            'description': 'Adjusted vertices near crossings with a bounded displacement and preserved connectivity.',
            'crossing_pairs_before': len(initial_check['hits']),
            'crossing_pairs_after': 0,
            'vertices_moved': int(np.count_nonzero(displacement)),
            'max_vertex_move_mm': float(displacement.max()),
        }
        return health, check, operation
    return None


def rebuild_closed_surface(source, initial_check, candidate_path, report_path, progress):
    """Reconstruct a folded single shell from its sampled solid interior."""
    from igl import point_mesh_squared_distance
    from scipy.ndimage import gaussian_filter
    from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray, vtk_to_numpy
    from vtkmodules.vtkCommonCore import vtkPoints
    from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkImageData, vtkPolyData
    from vtkmodules.vtkFiltersCore import vtkDecimatePro, vtkFlyingEdges3D
    from vtkmodules.vtkImagingStencil import vtkImageStencil, vtkPolyDataToImageStencil

    mesh = _indexed(trimesh.load(str(source), force='mesh', process=False))
    if mesh.volume <= 0:
        return None
    diagonal = mesh.scale
    pitch = min(.6, diagonal / 340)
    origin = mesh.bounds[0] - 3 * pitch
    dimensions = np.ceil((mesh.bounds[1] - origin) / pitch).astype(int) + 4
    if np.prod(dimensions) > 20_000_000:
        return None

    points = vtkPoints()
    points.SetData(numpy_to_vtk(np.asarray(mesh.vertices), deep=True))
    faces = np.asarray(mesh.faces, dtype=np.int64)
    cells = vtkCellArray()
    cells.SetData(numpy_to_vtkIdTypeArray(np.arange(0, 3 * (len(faces) + 1), 3), deep=True),
                  numpy_to_vtkIdTypeArray(faces.ravel(), deep=True))
    surface = vtkPolyData()
    surface.SetPoints(points)
    surface.SetPolys(cells)

    image = vtkImageData()
    image.SetOrigin(*origin)
    image.SetSpacing(pitch, pitch, pitch)
    image.SetDimensions(*dimensions)
    image.GetPointData().SetScalars(numpy_to_vtk(np.ones(np.prod(dimensions), dtype=np.uint8), deep=True))
    stencil = vtkPolyDataToImageStencil()
    stencil.SetInputData(surface)
    stencil.SetOutputOrigin(*origin)
    stencil.SetOutputSpacing(pitch, pitch, pitch)
    stencil.SetOutputWholeExtent(*image.GetExtent())
    interior = vtkImageStencil()
    interior.SetInputData(image)
    interior.SetStencilConnection(stencil.GetOutputPort())
    interior.SetBackgroundValue(0)
    interior.Update()
    mask = vtk_to_numpy(interior.GetOutput().GetPointData().GetScalars()).reshape(dimensions[::-1])

    contour = vtkFlyingEdges3D()
    contour.SetInputData(image)
    contour.SetValue(0, .5)
    decimate = vtkDecimatePro()
    decimate.SetInputConnection(contour.GetOutputPort())
    decimate.PreserveTopologyOn()
    decimate.SplittingOff()
    decimate.BoundaryVertexDeletionOff()
    decimate.SetFeatureAngle(45)
    decimate.SetMaximumError(.0004)
    target = min(150_000, max(60_000, len(faces)))
    for sigma in (1., .7, 1.3):
        progress('repair_crossings', 'Rebuilding the folded shell and checking the result against the source')
        smoothed = gaussian_filter(mask.astype(np.float32), sigma)
        image.GetPointData().SetScalars(numpy_to_vtk(smoothed.ravel(), deep=True))
        contour.Update()
        count = contour.GetOutput().GetNumberOfCells()
        if not count:
            continue
        decimate.SetTargetReduction(max(0., 1 - target / count))
        decimate.Update()
        output = decimate.GetOutput()
        if not 0 < output.GetNumberOfCells() <= 500_000:
            continue
        triangles = vtk_to_numpy(output.GetPolys().GetConnectivityArray()).reshape(-1, 3)
        reconstructed = _indexed(trimesh.Trimesh(vtk_to_numpy(output.GetPoints().GetData()), triangles, process=False))
        parts = sorted(reconstructed.split(only_watertight=False, repair=False), key=lambda item: item.area, reverse=True)
        if not parts or sum(part.area for part in parts[1:]) > .0005 * mesh.area:
            continue
        candidate = parts[0]
        if candidate.volume < 0:
            candidate.invert()
        volume_change = abs(candidate.volume - mesh.volume) / mesh.volume
        if candidate.euler_number != mesh.euler_number or volume_change > .02:
            continue
        health = inspect_mesh(candidate)
        if not health['watertight'] or health['components'] != 1:
            continue
        candidate_path.write_bytes(candidate.export(file_type='stl'))
        check = check_source_file(candidate_path, report_path, progress)
        if not check['passed']:
            continue

        distances = {}
        for name, a, b in (('source_to_repair', mesh, candidate), ('repair_to_source', candidate, mesh)):
            samples = np.vstack((a.vertices, a.triangles_center, a.vertices[a.edges_unique].mean(axis=1)))
            values = np.sqrt(np.maximum(0, point_mesh_squared_distance(samples, b.vertices, b.faces)[0]))
            distances[name] = {'samples': len(values), 'p95_mm': float(np.percentile(values, 95)),
                               'max_sampled_mm': float(values.max())}
        max_error = max(result['max_sampled_mm'] for result in distances.values())
        p95 = max(result['p95_mm'] for result in distances.values())
        # Folded areas may lose an overlapping sheet. Bound those local
        # changes separately from the typical deviation across the surface.
        if max_error > min(2., .01 * diagonal) or p95 > min(.4, .002 * diagonal):
            continue
        serialized = _indexed(trimesh.load(str(candidate_path), force='mesh', process=False))
        health = inspect_mesh(serialized)
        if not health['watertight'] or health['components'] != 1 or serialized.euler_number != mesh.euler_number:
            continue
        operation = {
            'operation': 'reconstruct_crossing_shell',
            'description': 'Rebuilt a closed shell from sampled solid occupancy and checked it against the source.',
            'reported_crossing_pairs_before': len(initial_check['hits']),
            'crossing_pairs_before_count_is_complete': initial_check['exhausted_nonadjacent_pairs'],
            'crossing_pairs_after': 0,
            'grid_spacing_mm': pitch,
            'volume_change_fraction': volume_change,
            'sampled_surface_deviation': distances,
            'discarded_fragment_count': len(parts) - 1,
        }
        return health, check, operation
    return None


def repair_crossings(source, repaired_path, check_path, repair, progress):
    """Check the working source and publish a repaired copy only after validation."""
    source, repaired_path, check_path = map(Path, (source, repaired_path, check_path))
    check = check_source_file(source, check_path, progress)
    if not check['hits'] or not repair['usable_mesh']:
        return repair
    diagnostic = check_path.with_name('pre-repair-crossings.json')
    copyfile(check_path, diagnostic)
    candidate = source.with_name('crossing-candidate.stl')
    candidate_check = check_path.with_name('crossing-candidate-check.json')
    progress('repair_crossings', 'Repairing crossings on a working copy')
    try:
        result = relax_crossings(source, check, candidate, candidate_check, progress)
        if result is None and repair['after']['components'] == 1:
            result = rebuild_closed_surface(source, check, candidate, candidate_check, progress)
        if result is None:
            return dict(repair, status='unresolved', usable_mesh=False, message=(
                'Automatic repair could not resolve the surface crossings within its geometry limits. '
                'The original mesh was preserved.'))
        health, clean_check, operation = result
        if operation['operation'] == 'relax_crossing_neighborhoods':
            message = f"Repaired surface crossings. Maximum vertex movement was {operation['max_vertex_move_mm']:.3f} mm."
        else:
            deviation = max(result['max_sampled_mm'] for result in operation['sampled_surface_deviation'].values())
            message = f"Rebuilt a watertight working mesh. Maximum sampled change from the source was {deviation:.3f} mm."
        candidate.replace(repaired_path)
        candidate_check.replace(check_path)
        return dict(repair, changed=True, after=health, repaired_sha256=clean_check['source_sha256'],
                    operations=[*repair['operations'], operation],
                    message=message)
    finally:
        candidate.unlink(missing_ok=True)
        candidate_check.unlink(missing_ok=True)
