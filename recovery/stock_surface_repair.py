"""Measure and resample axis-aligned stock with one countersunk through-bore."""
import numpy as np
import trimesh
from scipy.optimize import least_squares

from mesh2cad.fit import _circle2d


def _stock_bounds(points, band):
    lower_q, upper_q = np.quantile(points, [.001, .999], axis=0)

    def planes(levels):
        return np.array([
            np.median(points[abs(points[:, axis] - level) < band, axis])
            for axis, level in enumerate(levels)
        ])

    lower, upper = planes(lower_q), planes(upper_q)
    extent = upper - lower
    if min(extent) <= 4 * band or extent[2] > min(extent[:2]):
        raise ValueError("Expected axis-aligned plate stock")
    for axis in range(3):
        other = [i for i in range(3) if i != axis]
        for level in (lower[axis], upper[axis]):
            plane_points = points[abs(points[:, axis] - level) < band][:, other]
            if len(plane_points) < 12 or np.any(np.ptp(plane_points, axis=0) < extent[other] * .65):
                raise ValueError("Stock plane support does not span the measured plate")
    return lower, upper


def _profile_residual(params, points):
    x, y, radius, junction, slope = params
    radial = np.hypot(points[:, 0] - x, points[:, 1] - y)
    return radial - radius - np.maximum(points[:, 2] - junction, 0) * slope


def _profile_fit(points, lower, upper, band, tolerance):
    extent = upper - lower
    lower_wall = points[points[:, 2] < (lower[2] + upper[2]) / 2]
    if len(lower_wall) < 12:
        raise ValueError("Missing measured through-bore wall")

    x, y, radius = _circle2d(lower_wall[:, 0], lower_wall[:, 1])
    limits = (
        [lower[0], lower[1], band, lower[2] + band, .1],
        [upper[0], upper[1], min(extent[:2]) * .45, upper[2] - band, 3.],
    )
    candidates = []
    for fraction in (.25, .5, .75):
        initial = np.clip(
            [x, y, radius, lower[2] + fraction * extent[2], 1.],
            np.array(limits[0]) + 1e-6, np.array(limits[1]) - 1e-6,
        )
        fit = least_squares(
            _profile_residual, initial, args=(points,), bounds=limits,
            loss="soft_l1", f_scale=max(tolerance * .5, .02), max_nfev=200,
        )
        candidates.append((float(np.quantile(abs(fit.fun), .95)), fit.x))

    residual, params = min(candidates, key=lambda candidate: candidate[0])
    cx, cy, radius, junction, slope = params
    mouth_radius = radius + (upper[2] - junction) * slope
    clearance = min(cx - lower[0], upper[0] - cx, cy - lower[1], upper[1] - cy) - mouth_radius
    if clearance < 3 * band:
        raise ValueError("Measured countersink intersects stock perimeter")
    for wall in (points[points[:, 2] < junction - band], points[points[:, 2] > junction + band]):
        if len(wall) < 12:
            raise ValueError("Missing cylindrical or conical wall samples")
        angle = np.arctan2(wall[:, 1] - cy, wall[:, 0] - cx)
        sectors = np.unique(np.floor((angle + np.pi) / (2 * np.pi) * 8).astype(int))
        if len(sectors) < 7:
            raise ValueError("Insufficient circumferential wall coverage")
    if residual > max(1.5 * tolerance, .12):
        raise ValueError("Measured bore or cone residual exceeds the noise allowance")
    return params, mouth_radius, residual


def fit_supports(mesh, *, tolerance=.1, blocked_adjacency=None):
    """Return measured supports and diagnostics, or decline an unsupported source.

    Model exclusions apply only to curved-wall interiors. All stock and
    shared boundary samples remain available for the geometric checks.
    """
    diagnostics = {"method": "measured_stock_countersink", "supported": False}

    def decline(reason):
        return None, {**diagnostics, "reason": str(reason)}

    if not np.isfinite(tolerance) or tolerance <= 0:
        return decline("Invalid tolerance")
    if not mesh.is_volume or mesh.euler_number != 0 or mesh.body_count != 1:
        return decline("Expected one closed oriented genus-one surface")
    points = np.asarray(mesh.vertices, dtype=float)
    if len(points) < 100 or not np.isfinite(points).all():
        return decline("Insufficient finite source points")

    band = max(2 * tolerance, .12)
    try:
        lower, upper = _stock_bounds(points, band)
        stock_distance = np.minimum(abs(points - lower), abs(points - upper)).min(axis=1)
        interior = stock_distance > max(2.5 * tolerance, .2)
        retained = interior.copy()
        blocked_count = 0 if blocked_adjacency is None else len(blocked_adjacency)
        if blocked_count:
            adjacent_faces = np.unique(blocked_adjacency)
            retained[np.unique(mesh.faces[adjacent_faces])] = False
        curve_points = points[retained]
        diagnostics.update(
            blocked_pairs=blocked_count, stock_fit_vertices=len(points), curve_fit_vertices=len(curve_points),
            excluded_curve_vertices=int(np.count_nonzero(interior & ~retained)),
        )
        if len(curve_points) < 35:
            return decline("Insufficient independent curved wall support")
        params, mouth_radius, error = _profile_fit(curve_points, lower, upper, band, tolerance)
    except (ValueError, RuntimeError, ArithmeticError, np.linalg.LinAlgError) as exc:
        return decline(exc)

    cx, cy, radius, junction, slope = params
    radial = np.hypot(points[:, 0] - cx, points[:, 1] - cy)
    # Stock end planes cannot explain vertices inside an expected opening.
    stock_distance[(radial < radius - 2 * tolerance) & (points[:, 2] < junction)] = np.inf
    stock_distance[(radial < mouth_radius - 2 * tolerance) & (points[:, 2] > upper[2] - band)] = np.inf
    full_residual = np.minimum(stock_distance, abs(_profile_residual(params, points)))
    q99 = float(np.quantile(full_residual, .99))
    if q99 > max(3 * tolerance, .25):
        return decline("Unsupported source features away from measured surfaces")
    supports = {
        "kind": "axis_z_stock_countersunk_through_bore", "bounds": [lower.tolist(), upper.tolist()],
        "center_xy": [float(cx), float(cy)], "bore_radius": float(radius), "join_z": float(junction),
        "cone_slope": float(slope), "top_radius": float(mouth_radius), "tolerance": tolerance,
    }
    diagnostics.update(supported=True, curve_q95_mm=error, source_surface_q99_mm=q99, parameters=supports)
    return supports, diagnostics


def build_solid(supports):
    """Build the native shape from the measured common-axis profile."""
    import cadquery as cq
    from OCP.BRepCheck import BRepCheck_Analyzer

    if supports.get("kind") != "axis_z_stock_countersunk_through_bore":
        raise ValueError("Unsupported support schema")
    lower, upper = np.asarray(supports["bounds"])
    cx, cy = supports["center_xy"]
    radius, mouth_radius = supports["bore_radius"], supports["top_radius"]
    junction, slope = supports["join_z"], supports["cone_slope"]
    margin = max(.01, supports["tolerance"])
    stock = cq.Solid.makeBox(*(upper - lower), cq.Vector(*lower))
    bore = cq.Solid.makeCylinder(radius, upper[2] - lower[2] + 2 * margin,
                                 cq.Vector(cx, cy, lower[2] - margin))
    cone = cq.Solid.makeCone(radius, mouth_radius + margin * slope,
                             upper[2] - junction + margin, cq.Vector(cx, cy, junction))
    shape = stock.cut(bore.fuse(cone)).clean()
    solids = shape.Solids()
    if len(solids) != 1 or not BRepCheck_Analyzer(solids[0].wrapped, True, False, True).IsValid():
        raise ValueError("Native measured supports fail exact solid validation")
    return solids[0].wrapped


def _shared_ring_mesh(supports):
    lower, upper = np.asarray(supports["bounds"])
    cx, cy = supports["center_xy"]
    radius, mouth_radius, junction = supports["bore_radius"], supports["top_radius"], supports["join_z"]
    corners = np.array([
        [lower[0], lower[1]], [upper[0], lower[1]], [upper[0], upper[1]], [lower[0], upper[1]],
    ])
    angles = np.sort(np.r_[
        np.linspace(-np.pi, np.pi, 160, endpoint=False),
        np.arctan2(corners[:, 1] - cy, corners[:, 0] - cx),
    ])
    angles = angles[np.r_[True, np.diff(angles) > 1e-9]]
    cos, sin = np.cos(angles), np.sin(angles)
    x_boundary = np.where(cos > 0, upper[0] - cx, lower[0] - cx)
    y_boundary = np.where(sin > 0, upper[1] - cy, lower[1] - cy)
    outer = np.minimum(
        np.divide(x_boundary, cos, out=np.full(len(cos), np.inf), where=abs(cos) > 1e-12),
        np.divide(y_boundary, sin, out=np.full(len(sin), np.inf), where=abs(sin) > 1e-12),
    )

    def ring(radial, z):
        return np.c_[cx + radial * cos, cy + radial * sin, np.full(len(angles), z)]

    # The shell is one cyclic strip. Keep a shared ring at each profile
    # corner, and include every rectangle corner in the angular stations.
    profile = [
        ring(outer, lower[2]), ring(radius, lower[2]), ring(radius, junction),
        ring(mouth_radius, upper[2]), ring(outer, upper[2]),
    ]
    rings = [
        start * (1 - t) + end * t
        for start, end in zip(profile, profile[1:] + profile[:1])
        for t in np.linspace(0, 1, 9)[:-1]
    ]
    columns = len(angles)
    faces = []
    for row in range(len(rings)):
        for index in range(columns):
            a = row * columns + index
            b = row * columns + (index + 1) % columns
            c = ((row + 1) % len(rings)) * columns + index
            d = ((row + 1) % len(rings)) * columns + (index + 1) % columns
            faces.extend(([a, b, d], [a, d, c]))
    mesh = trimesh.Trimesh(np.concatenate(rings), faces, process=False)
    mesh.fix_normals()
    return mesh


def repair_candidate(mesh, *, tolerance=.1):
    """Propose one mesh-only repair for subsequent serialized topology and fidelity audits."""
    from OCP.StdFail import StdFail_NotDone

    supports, diagnostics = fit_supports(mesh, tolerance=tolerance)
    if supports is None:
        return None, diagnostics
    try:
        build_solid(supports)
        candidate = _shared_ring_mesh(supports)
        if not candidate.is_volume or candidate.euler_number != mesh.euler_number or candidate.body_count != 1:
            raise ValueError("Resampled shell topology does not match the source")
    except (ValueError, RuntimeError, ArithmeticError, StdFail_NotDone) as exc:
        return None, {**diagnostics, "candidate": False, "reason": str(exc)}
    diagnostics.update(
        candidate=True, repair="measured shared-ring surface resampling",
        triangles=len(candidate.faces), euler_number=int(candidate.euler_number),
    )
    return candidate, diagnostics
