'Conservative routing and planar evidence for Smooth.'
import numpy as np


def isolated_creases(mesh, regions):
    if (not regions or not any(r.unresolved for r in regions)
            or any(r.kind != 'plane' for r in regions)
            or len(regions)*2 > len(mesh.faces) or not mesh.is_volume):
        return None
    owner = np.full(len(mesh.faces), -1)
    normals = []
    peak = 0.
    for i, r in enumerate(regions):
        ids = np.asarray(list(r.tris), dtype=int)
        if not len(ids) or (owner[ids] >= 0).any():
            return None
        owner[ids] = i
        n = np.average(mesh.face_normals[ids], axis=0, weights=mesh.area_faces[ids])
        if np.linalg.norm(n) < .999999:
            return None
        n /= np.linalg.norm(n)
        normals.append(n)
        v = mesh.vertices[np.unique(mesh.faces[ids])]
        peak = max(peak, float(np.max(np.abs((v-v.mean(axis=0)) @ n))))
    if (owner < 0).any() or peak > min(.001, max(1e-7, mesh.scale*2e-6)):
        return None
    shallow = set()
    for a,b in np.unique(np.sort(owner[mesh.face_adjacency],axis=1),axis=0):
        if a == b:
            continue
        angle = np.degrees(np.arccos(np.clip(normals[a] @ normals[b], -1, 1)))
        if angle < 8:
            return None
        if angle < 35:
            if a in shallow or b in shallow:
                return None
            shallow.update((a,b))
    if not shallow or any(r.unresolved and (i not in shallow or len(r.tris)<2)
                          for i,r in enumerate(regions)):
        return None
    return dict(isolated_creases=len(shallow)//2, max_plane_residual_mm=peak)


def supported_stock(mesh):
    from .opening_refit.construction import _frame, _planes
    if len(mesh.faces)>6000 or mesh.euler_number != 2:
        return False
    try:
        local, span, _ = _frame(mesh)
        outer, _ = _planes(local, span)
    except (ValueError, RuntimeError, np.linalg.LinAlgError):
        return False
    support = 0.
    sides = set()
    coverage = np.zeros(3)
    for axis,h,_,sign in outer:
        if sign != (1 if h > span[axis]/2 else -1):
            return False
        sides.add((axis,sign))
        mask = ((local.face_normals[:,axis]*sign > 1-1e-7) &
                (abs(local.triangles_center[:,axis]-h)<.001))
        area = local.area_faces[mask].sum()
        if area < .05*np.prod(np.delete(span,axis)):
            return False
        coverage[axis] += area / np.prod(np.delete(span,axis))
        support += area
    return len(sides)==6 and bool(coverage.min() >= .9 and support >= .4*local.area)


def compact_stock(q, raw, triangles):
    counts = q['step_quality']['surface_type_counts']
    return (q['acceptance']['accepted'] and not raw['faces_fallback']
            and not raw['unresolved_faces'] and sum(counts.values())*8 <= triangles
            and set(counts) <= {'plane','cylinder','sphere','torus','cone'})
