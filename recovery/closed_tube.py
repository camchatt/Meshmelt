"""Recover a periodic spline solid from a triangulated, unbranched closed tube."""
import numpy as np
from scipy import sparse
from scipy.interpolate import CubicSpline
from scipy.sparse.linalg import eigsh
from scipy.spatial.transform import Rotation
import trimesh
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepLib import BRepLib
from OCP.Geom import Geom_BSplineSurface
from OCP.TColgp import TColgp_Array2OfPnt
from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal
from OCP.TopAbs import TopAbs_SHELL
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Pnt


class UnsupportedClosedTube(ValueError):
    """The mesh does not admit the supported tube parameterization."""


def normalize(vectors):
    return vectors / np.linalg.norm(vectors, axis=-1, keepdims=True)


def phase_delta(phase, reference):
    return (phase - reference + np.pi) % (2 * np.pi) - np.pi


def intrinsic_phase(mesh):
    # Cotangent Laplacian with lumped area mass avoids a vertex-density bias.
    faces = mesh.faces
    corners = mesh.vertices[faces]
    twice_area = 2 * mesh.area_faces
    weights = []
    for corner in range(3):
        first = corners[:, (corner + 1) % 3] - corners[:, corner]
        second = corners[:, (corner + 2) % 3] - corners[:, corner]
        weights.append(np.einsum("ij,ij->i", first, second) / (2 * twice_area))
    rows = np.roll(faces, -1, axis=1).T.ravel()
    cols = np.roll(faces, -2, axis=1).T.ravel()
    adjacency = sparse.coo_matrix((np.concatenate(weights), (rows, cols)),
                                  shape=(len(mesh.vertices),) * 2).tocsr()
    adjacency = adjacency + adjacency.T
    laplacian = sparse.diags(np.asarray(adjacency.sum(axis=1)).ravel()) - adjacency
    mass = np.bincount(faces.ravel(), np.repeat(mesh.area_faces / 3, 3),
                       minlength=len(mesh.vertices))
    values, modes = eigsh(laplacian, k=3, M=sparse.diags(mass), sigma=-1e-8, which="LM",
                          v0=np.random.default_rng(42).standard_normal(len(mass)))
    modes = modes[:, np.argsort(values)[1:3]]
    radii = np.linalg.norm(modes, axis=1)
    if radii.min() < 0.1 * np.median(radii):
        raise UnsupportedClosedTube("The intrinsic phase has an ambiguous origin.")
    return np.arctan2(modes[:, 1], modes[:, 0])


def section_anchors(mesh, phase, stations):
    edges = mesh.edges_unique
    p0, p1 = phase[edges].T
    delta = phase_delta(p1, p0)
    if np.max(np.abs(delta)) > 0.65:
        raise UnsupportedClosedTube("The longitudinal phase is discontinuous on mesh edges.")
    v0, v1 = mesh.vertices[edges].transpose(1, 0, 2)
    centers = []
    for station in stations:
        offset = phase_delta(station, p0)
        active = (offset * delta > 0) & (np.abs(offset) < np.abs(delta))
        if active.sum() < 8:
            raise UnsupportedClosedTube("Too few mesh edges cross a longitudinal station.")
        points = v0[active] + (offset[active] / delta[active])[:, None] * (v1 - v0)[active]
        centers.append(points.mean(axis=0))
    return np.array(centers)


def sections(mesh, phase, stations, centers):
    # A local phase window prevents a nearby but unrelated strand from entering a section.
    n = len(stations)
    smooth = CubicSpline(np.linspace(0, 1, n + 1), np.vstack((centers, centers[0])),
                         bc_type="periodic")
    tangents = normalize(smooth(np.arange(n) / n, 1))
    face_phase = np.angle(np.exp(1j * phase[mesh.faces]).mean(axis=1))
    loops = []
    for station, center, tangent in zip(stations, centers, tangents):
        nearby = np.flatnonzero(np.abs(phase_delta(face_phase, station)) < 0.43)
        segments = trimesh.intersections.mesh_plane(mesh, tangent, center, local_faces=nearby)
        if len(segments) < 8:
            raise UnsupportedClosedTube("A normal section has insufficient mesh support.")
        path = trimesh.load_path(segments)
        closed = path.discrete
        if len(closed) != 1 or not path.is_closed:
            raise UnsupportedClosedTube("A normal section does not isolate one closed loop.")
        loops.append(closed[0])
    return tangents, loops


def polygon_center(loop):
    lengths = np.linalg.norm(np.diff(loop, axis=0), axis=1)
    return np.average((loop[:-1] + loop[1:]) / 2, weights=lengths, axis=0)


def frames(tangents):
    # Distribute the residual twist so the transported frame closes continuously.
    anchor = np.eye(3)[np.argmin(np.abs(tangents[0]))]
    normal = normalize(np.cross(tangents[0], anchor))
    basis = [normal]
    for a, b in zip(tangents, np.roll(tangents, -1, axis=0)):
        axis = np.cross(a, b)
        sine = np.linalg.norm(axis)
        if np.dot(a, b) < 0.5:
            raise UnsupportedClosedTube("Adjacent section directions turn too sharply.")
        if sine > 1e-12:
            normal = Rotation.from_rotvec(axis / sine * np.arctan2(sine, np.dot(a, b))).apply(normal)
        basis.append(normal)
    twist = np.arctan2(np.dot(np.cross(basis[-1], basis[0]), tangents[0]),
                       np.dot(basis[-1], basis[0]))
    normal = Rotation.from_rotvec(tangents * (twist * np.arange(len(tangents)) /
                                              len(tangents))[:, None]).apply(basis[:-1])
    return normal, np.cross(tangents, normal)


def cross_2d(a, b):
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def sample_loop(loop, center, normal, binormal, sides):
    points = (loop - center) @ np.column_stack((normal, binormal))
    start, end = points[:-1], points[1:]
    edge = end - start
    angle = 2 * np.pi * (np.arange(sides) + 0.173) / sides
    rays = np.column_stack((np.cos(angle), np.sin(angle)))
    denominator = cross_2d(rays[:, None, :], edge)
    with np.errstate(divide="ignore", invalid="ignore"):
        radius = cross_2d(start, edge) / denominator
        fraction = cross_2d(start, rays[:, None, :]) / denominator
    hits = (radius > 0) & (fraction >= 0) & (fraction < 1)
    if not np.all(hits.sum(axis=1) == 1):
        raise UnsupportedClosedTube("A section is not star-shaped about its center.")
    radial_samples = radius[hits]
    directions = rays @ np.vstack((normal, binormal))
    return center + radial_samples[:, None] * directions


def periodic_poles(samples, axis):
    # At each uniform cubic knot OCCT uses [1, 4, 1]/6 on cyclic poles.
    count = samples.shape[axis]
    response = (4 + 2 * np.cos(2 * np.pi * np.arange(count) / count)) / 6
    shape = [1] * samples.ndim
    shape[axis] = count
    return np.fft.ifft(np.fft.fft(samples, axis=axis) / response.reshape(shape),
                       axis=axis).real


def periodic_surface(samples):
    n, m = samples.shape[:2]
    control = periodic_poles(periodic_poles(samples, 0), 1)
    poles = TColgp_Array2OfPnt(1, n, 1, m)
    for i, j in np.ndindex(n, m):
        poles.SetValue(i + 1, j + 1, gp_Pnt(*control[i, j]))
    knots_u, knots_v = TColStd_Array1OfReal(1, n + 1), TColStd_Array1OfReal(1, m + 1)
    mult_u, mult_v = TColStd_Array1OfInteger(1, n + 1), TColStd_Array1OfInteger(1, m + 1)
    for knots, multiplicities, count in ((knots_u, mult_u, n), (knots_v, mult_v, m)):
        for i in range(count + 1):
            knots.SetValue(i + 1, i / count)
            multiplicities.SetValue(i + 1, 1)
    # OCCT's cubic periodic convention places the first sample one knot
    # before zero. Negative parameters wrap within the same surface.
    surface = Geom_BSplineSurface(poles, knots_u, knots_v, mult_u, mult_v, 3, 3, True, True)
    offset_u, offset_v = -1 / n, -1 / m
    for i, j in ((0, 0), (n // 2, m // 3), (n - 1, m - 1)):
        point = surface.Value(offset_u + i / n, offset_v + j / m)
        if np.linalg.norm(np.array(point.Coord()) - samples[i, j]) > 1e-7:
            raise RuntimeError("Periodic spline does not interpolate its section stations.")
    return surface, offset_u, offset_v

def solid_from_surface(surface, offset_u, offset_v):
    # Split the same support in both directions to export shared edges without seam faces.
    sewing = BRepBuilderAPI_Sewing(1e-6)
    for i, j in np.ndindex(2, 2):
        u, v = offset_u + i / 2, offset_v + j / 2
        sewing.Add(BRepBuilderAPI_MakeFace(surface, u, u + 0.5, v, v + 0.5, 1e-7).Face())
    sewing.Perform()
    shell = sewing.SewedShape()
    if shell.ShapeType() != TopAbs_SHELL or sewing.NbFreeEdges() != 0:
        raise UnsupportedClosedTube("The four fitted faces did not sew into one shell.")
    solid = BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(shell)).Solid()
    if not BRepLib.OrientClosedSolid_s(solid) or not BRepCheck_Analyzer(solid, True).IsValid():
        raise UnsupportedClosedTube("The fitted shell did not form a valid oriented solid.")
    return solid


def build(mesh, rings=144, sides=24):
    """Return a BRep and measurements. Call the STEP acceptance gate before using it."""
    if (not mesh.is_watertight or not mesh.is_winding_consistent or mesh.euler_number != 0
            or mesh.body_count != 1 or np.any(mesh.area_faces <= 0)):
        raise UnsupportedClosedTube("Expected one closed, consistently oriented genus-one mesh.")
    phase = intrinsic_phase(mesh)
    stations = -np.pi + 2 * np.pi * (np.arange(rings) + 0.319) / rings
    centers = section_anchors(mesh, phase, stations)
    for _ in range(2):
        tangents, loops = sections(mesh, phase, stations, centers)
        centers = np.array([polygon_center(loop) for loop in loops])
    tangents, loops = sections(mesh, phase, stations, centers)
    centers = np.array([polygon_center(loop) for loop in loops])
    normals, binormals = frames(tangents)
    grid = np.array([sample_loop(loop, center, normal, binormal, sides)
                     for loop, center, normal, binormal in zip(loops, centers, normals, binormals)])
    surface, u, v = periodic_surface(grid)
    return solid_from_surface(surface, u, v), {
        "strategy": "closed_tube", "section_count": rings, "samples_per_section": sides,
        "spline_faces": 4, "source_triangle_count": len(mesh.faces)
    }
