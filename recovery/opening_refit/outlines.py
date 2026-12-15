"""Meshmelt tangent construction and planar section tracking, from the smooth integration branch."""
import numpy as np
from collections import Counter
from dataclasses import dataclass
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from mesh2cad.freeform import _boundary_loops

def tangent_chain(centers, radii, signs):
    delta = np.roll(centers,-1,axis=0)-centers
    length = np.linalg.norm(delta,axis=1)
    signed = radii*signs
    angle = np.arctan2(delta[:,1],delta[:,0])-np.arcsin(np.clip((np.roll(signed,-1)-signed)/length,-.999999,.999999))
    left=np.column_stack((-np.sin(angle),np.cos(angle)))
    ends=centers-signed[:,None]*left
    starts=centers-signed[:,None]*np.roll(left,1,axis=0)
    return starts,ends


@dataclass
class PlanarSection:
    triangles: np.ndarray
    loops: list
    origin: np.ndarray
    normal: np.ndarray
    area: float


def retained_components(mesh, fitted):
    """Separate remaining regions using only adjacency across retained edges."""
    triangles = np.flatnonzero(~fitted)
    if not len(triangles):
        return []
    pairs = mesh.face_adjacency[np.all(~fitted[mesh.face_adjacency], axis=1)]
    left, right = np.searchsorted(triangles, pairs).T
    graph = coo_matrix((np.ones(len(pairs)), (left, right)), shape=(len(triangles),) * 2)
    _, labels = connected_components(graph.tocsr(), directed=False)
    order = np.argsort(labels, kind='stable')
    return np.split(triangles[order], np.flatnonzero(np.diff(labels[order])) + 1)


def planar_sections(mesh, precision=1e-7, min_triangles=2, min_area=0.):
    """Identify connected, coplanar source triangles and keep their real holes."""
    adjacency = mesh.face_adjacency
    normals = mesh.face_normals
    normal_error = np.linalg.norm(np.cross(normals[adjacency[:, 0]], normals[adjacency[:, 1]]), axis=1)
    aligned = np.einsum('ij,ij->i', normals[adjacency[:, 0]], normals[adjacency[:, 1]]) > 0
    pairs = adjacency[(normal_error <= precision) & aligned]
    graph = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(len(mesh.faces),) * 2)
    _, labels = connected_components(graph.tocsr(), directed=False)
    order = np.argsort(labels, kind='stable')
    breaks = np.flatnonzero(np.diff(labels[order])) + 1
    sections = []
    for triangles in np.split(order, breaks):
        if len(triangles) < 2:
            continue
        if len(triangles) < min_triangles and float(mesh.area_faces[triangles].sum()) < min_area:
            continue
        faces = mesh.faces[triangles]
        points = mesh.vertices[np.unique(faces)]
        origin = points.mean(axis=0)
        normal = normals[triangles[np.argmax(mesh.area_faces[triangles])]]
        if np.max(abs((points - origin) @ normal)) > precision:
            continue
        boundary = Counter(tuple(sorted((int(a), int(b)))) for face in faces for a, b in zip(face, np.roll(face, -1)))
        loops = _boundary_loops(faces)
        loop_edges = Counter(tuple(sorted((int(a), int(b)))) for loop in loops for a, b in zip(loop, np.roll(loop, -1)))
        if not loops or loop_edges != Counter({edge: 1 for edge, uses in boundary.items() if uses == 1}):
            continue
        if any(len(loop) < 3 or len(set(loop)) != len(loop) for loop in loops):
            continue
        if len({int(v) for loop in loops for v in loop}) != sum(map(len, loops)):
            continue
        sections.append(PlanarSection(triangles, loops, origin, normal, float(mesh.area_faces[triangles].sum())))
    return sorted(sections, key=lambda section: -section.area)


def feature_samples(m,anchor,loop,stop=None,limit=3000,return_ids=False):
    # Flood through the source triangles to the next supporting plane.
    blocked=set(anchor.triangles)
    if stop is not None:blocked.update(stop.triangles)
    from collections import defaultdict
    neighbors=defaultdict(list)
    for a,b in m.face_adjacency:
        if a not in blocked and b not in blocked:
            neighbors[a].append(b);neighbors[b].append(a)
    stack=list(set(np.flatnonzero(np.isin(m.faces,loop).sum(1)>=2))-blocked)
    if not stack:raise ValueError("No wall behind loop")
    seen={stack.pop()}
    stack=list(seen)
    while stack:
        for j in neighbors[stack.pop()]:
            if j not in seen:
                seen.add(j);stack.append(j)
                if len(seen)>limit:raise ValueError("Not an isolated pocket or through wall")
    ids=np.unique(m.faces[list(seen)])
    if not set(loop).issubset(ids):raise ValueError("Incomplete mouth")
    if return_ids:return np.array(sorted(seen))
    return np.asarray(m.vertices[ids])

