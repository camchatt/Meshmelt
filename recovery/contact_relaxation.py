"""Localize a same-connectivity repair using the importer's triangle predicate."""
import igl
import numpy as np
import trimesh
from scipy.spatial import cKDTree


def _moving_face_pairs(faces, source, proposal, moving_faces):
    # Swept boxes bound every position between the original and proposed points.
    source_triangles = source[faces]
    proposed_triangles = proposal[faces]
    low = np.minimum(source_triangles.min(axis=1), proposed_triangles.min(axis=1))
    high = np.maximum(source_triangles.max(axis=1), proposed_triangles.max(axis=1))
    centers = (low + high) / 2
    radii = np.linalg.norm(high - low, axis=1) / 2
    # A few large cap triangles must not inflate every bounding-box query.
    sizes = np.frexp(radii)[1]
    trees = []
    for size in np.unique(sizes):
        ids = np.flatnonzero(sizes == size)
        trees.append((ids, cKDTree(centers[ids]), radii[ids].max()))
    budget = 5_000_000
    pairs = []
    pair_count = 0
    for i in moving_faces:
        neighbors = [
            ids[tree.query_ball_point(centers[i], radii[i] + max_radius + 1e-6)]
            for ids, tree, max_radius in trees
        ]
        nearby = np.concatenate(neighbors)
        budget -= len(nearby)
        if budget < 0:
            return None
        overlaps = np.all(low[nearby] <= high[i], axis=1) & np.all(high[nearby] >= low[i], axis=1)
        nearby = nearby[overlaps]
        adjacent = np.any(faces[nearby, :, None] == faces[i], axis=(1, 2))
        nearby = nearby[~adjacent]
        if len(nearby):
            pairs.append(np.sort(np.column_stack((np.full(len(nearby), i), nearby)), axis=1))
            pair_count += len(nearby)
            if pair_count > 300_000:
                return None
    return np.unique(np.vstack(pairs), axis=0) if pairs else np.empty((0, 2), dtype=int)


def _contact_faces(vertices, faces, pairs):
    triangles = vertices[faces]
    low = triangles.min(axis=1)
    high = triangles.max(axis=1)
    i, j = pairs.T
    overlaps = np.all(low[i] <= high[j], axis=1) & np.all(low[j] <= high[i], axis=1)
    i, j = i[overlaps], j[overlaps]
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    for reverse in (False, True):
        a, b = (j, i) if reverse else (i, j)
        signed = np.einsum('ijk,ik->ij', triangles[b] - triangles[a, 0, None], normals[a])
        survives = (signed.min(axis=1) <= 1e-9) & (signed.max(axis=1) >= -1e-9)
        i, j = i[survives], j[survives]
    collided = set()
    for a, b in zip(i, j):
        points = [point[None, :] for point in (*triangles[a], *triangles[b])]
        if igl.tri_tri_intersection_test_3d(*points)[0]:
            collided.update((a, b))
    return np.fromiter(collided, dtype=int)


def restore_source_geometry(source_mesh, candidate_mesh):
    """Keep original vertices wherever the proposed correction is unnecessary.

    Only vertices on still-crossing triangles move toward their proposed positions.
    Candidate adoption requires a separate full check of the serialized mesh.
    """
    def unchanged(reason):
        return candidate_mesh, {'used': False, 'reason': reason}

    faces = np.asarray(source_mesh.faces)
    if not np.array_equal(faces, candidate_mesh.faces) or len(source_mesh.vertices) != len(candidate_mesh.vertices):
        return unchanged('Vertex correspondence unavailable')
    source = np.asarray(source_mesh.vertices, dtype=np.float32).astype(float)
    proposal = np.asarray(candidate_mesh.vertices, dtype=np.float32).astype(float)
    delta = proposal - source
    changed = np.any(delta != 0, axis=1)
    affected = np.flatnonzero(np.any(changed[faces], axis=1))
    if not 0 < len(affected) <= 6000:
        return unchanged('Outside the local contact budget')
    pairs = _moving_face_pairs(faces, source, proposal, affected)
    if pairs is None:
        return unchanged('Swept intersection search exceeds the local budget')
    weight = np.zeros(len(source))
    for iteration in range(33):
        # Binary STL is the handoff format. Test the exact values it will store.
        points = (source + delta * weight[:, None]).astype(np.float32).astype(float)
        contacts = _contact_faces(points, faces, pairs)
        if not len(contacts):
            if not iteration:
                return unchanged('No local crossings to resolve')
            motion = np.linalg.norm(points - source, axis=1)
            result = trimesh.Trimesh(points, faces.copy(), process=False)
            return result, {
                'used': True, 'iterations': iteration, 'swept_nonadjacent_pairs': len(pairs),
                'proposed_moving_vertices': int(changed.sum()),
                'retained_moving_vertices': int(np.count_nonzero(motion)),
                'max_corresponding_vertex_motion_mm': float(motion.max()),
                'rms_corresponding_vertex_motion_mm': float(np.sqrt(np.mean(motion**2))),
            }
        ids = np.unique(faces[contacts])
        ids = ids[changed[ids] & (weight[ids] < 1)]
        if not len(ids):
            break
        weight[ids] = np.minimum(1., weight[ids] + .08)
    return unchanged('Local restoration did not clear all contacts')

