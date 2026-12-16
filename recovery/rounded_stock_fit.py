"""Fit and build a single native round protrusion on axis-aligned planar stock."""
import numpy as np
from scipy.optimize import least_squares

from mesh2cad.fit import _circle2d, fit_sphere


def _level(values, band, *, high=False):
    tail = np.quantile(values, .99 if high else .01)
    return float(np.median(values[abs(values - tail) < band]))


def _stock(points, band):
    xmin = _level(points[:, 0], band)
    xmax = _level(points[:, 0], band, high=True)
    ymin = _level(points[:, 1], band)
    ymax = _level(points[:, 1], band, high=True)
    bottom = _level(points[:, 2], band)
    if min(xmax - xmin, ymax - ymin) <= 10 * band:
        raise ValueError("Insufficient rectangular stock support")

    distances = np.column_stack((
        abs(points[:, 0] - xmin), abs(points[:, 0] - xmax),
        abs(points[:, 1] - ymin), abs(points[:, 1] - ymax),
    )).min(axis=1)
    perimeter = points[distances < band]
    if not len(perimeter):
        raise ValueError("The mesh has no supported stock perimeter")

    # Retain the full stock sample. Predicted seams can contain most stock
    # corners, which still constrain stock extents and the mating plane.
    top = _level(perimeter[:, 2], band, high=True)
    if top - bottom < 3 * band:
        raise ValueError("No separated rectangular stock levels")
    wall = np.minimum.reduce((distances, abs(points[:, 2] - bottom), abs(points[:, 2] - top)))
    if np.quantile(wall[points[:, 2] <= top + band], .95) > 1.5 * band:
        raise ValueError("The mesh has unsupported stock faces or openings")
    return xmin, xmax, ymin, ymax, bottom, top


def _curved_support(mesh, blocked):
    if blocked is None or not len(blocked):
        return np.ones(len(mesh.vertices), dtype=bool), 0
    faces = np.unique(np.asarray(blocked, dtype=int))
    vertices = np.unique(mesh.faces[faces])
    keep = np.ones(len(mesh.vertices), dtype=bool)
    keep[vertices] = False
    return keep, len(vertices)


def _inside(cx, cy, radius, bounds, band):
    xmin, xmax, ymin, ymax, _, _ = bounds
    return xmin + band < cx - radius and cx + radius < xmax - band and (
        ymin + band < cy - radius and cy + radius < ymax - band
    )


def _sphere_fit(points, bounds, band, tolerance):
    initial = fit_sphere(points)
    if initial is None:
        return None

    def residual(params):
        return np.linalg.norm(points - params[:3], axis=1) - params[3]

    fit = least_squares(residual, np.r_[initial.c, initial.r],
                        loss="soft_l1", f_scale=tolerance * .5, max_nfev=150)
    cx, cy, cz, radius = fit.x
    top = bounds[-1]
    if radius > 0 and cz + radius > top and cz < top + tolerance and _inside(cx, cy, radius, bounds, band):
        return "sphere", float(np.quantile(abs(fit.fun), .95)), fit.x
    return None


def _fillet_fit(points, upper, bounds, band, tolerance):
    xmin, xmax, ymin, ymax, _, top = bounds
    span = min(xmax - xmin, ymax - ymin)
    peak = _level(upper[:, 2], band, high=True)
    profile = points[points[:, 2] < peak - band]
    if len(profile) < 40:
        return None
    cx, cy, _ = _circle2d(profile[:, 0], profile[:, 1])
    radii = np.hypot(profile[:, 0] - cx, profile[:, 1] - cy)
    height = profile[:, 2] - top
    radius = float(np.median(radii[height >= np.median(height)]))
    relief = radii - radius
    lower_arc = (height <= np.quantile(height, .25)) & (relief > tolerance * .5)
    if np.count_nonzero(lower_arc) < 12:
        return None
    z, d = height[lower_arc], relief[lower_arc]
    # Solve (d - f)^2 + (z - f)^2 = f^2 for the arc whose center is
    # outside the stem and above the stock. A near-zero initial radius
    # can otherwise make the entire profile look cylindrical to the solver.
    fillet = float(np.median(d + z + np.sqrt(2 * d * z)))

    def residual(params):
        x, y, r, f = params
        radial = np.hypot(profile[:, 0] - x, profile[:, 1] - y)
        z = profile[:, 2]
        # A single profile owns both tangencies. The torus section is
        # centered at (r + f, top + f) in the radial/axial plane.
        return np.where(z >= top + f, radial - r,
                        np.hypot(radial - (r + f), z - (top + f)) - f)

    lower = np.array([xmin, ymin, band, band / 3])
    upper_bounds = np.array([xmax, ymax, span * .45, min(peak - top, span * .3)])
    if np.any(lower >= upper_bounds):
        return None
    initial = np.clip([cx, cy, radius, fillet], lower, upper_bounds)
    fit = least_squares(residual, initial, bounds=(lower, upper_bounds),
                        loss="soft_l1", f_scale=tolerance * .5, max_nfev=220)
    cx, cy, radius, fillet = fit.x
    cap = upper[upper[:, 2] > peak - band]
    cap_radius = np.hypot(cap[:, 0] - cx, cap[:, 1] - cy)
    if (peak - top > fillet + band and max(cap_radius, default=0) < radius + 3 * tolerance
            and _inside(cx, cy, radius + fillet, bounds, band)):
        return "filleted_cylinder", float(np.quantile(abs(fit.fun), .95)), np.r_[fit.x, peak]
    return None


def _native_solid(kind, params, bounds, band):
    import cadquery as cq

    xmin, xmax, ymin, ymax, bottom, top = bounds
    width, depth = xmax - xmin, ymax - ymin
    stock = cq.Solid.makeBox(width, depth, top - bottom, cq.Vector(xmin, ymin, bottom))
    if kind == "sphere":
        cx, cy, cz, radius = params
        ball = cq.Solid.makeSphere(radius, cq.Vector(cx, cy, cz), angleDegrees1=-90, angleDegrees2=90)
        clip = cq.Solid.makeBox(width, depth, float(cz + radius - top + band), cq.Vector(xmin, ymin, top))
        return stock.fuse(ball.intersect(clip)).clean()

    cx, cy, radius, fillet, peak = params
    cylinder = cq.Solid.makeCylinder(radius, peak - top + band, cq.Vector(cx, cy, top - band))
    solid = stock.fuse(cylinder).clean()
    junctions = [edge for edge in solid.Edges()
                 if edge.geomType() == "CIRCLE" and abs(edge.Center().z - top) < band * .1]
    if len(junctions) != 1:
        raise ValueError("The native cylinder junction could not be uniquely identified")
    # OCCT builds the torus and both shared trim circles together. The
    # plane, fillet and cylinder therefore use the same exact tangent edges.
    return solid.fillet(float(fillet), junctions).clean()


def build(mesh, tolerance, blocked_adjacency=None):
    """Return a native TopoDS solid and fit diagnostics, or decline the source."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.StdFail import StdFail_NotDone

    diagnostics = {"method": "native_rounded_stock", "supported": False}

    def decline(reason):
        return None, {**diagnostics, "reason": str(reason)}

    if not mesh.is_volume or mesh.euler_number != 2 or mesh.body_count != 1:
        return decline("Expected one closed, genus-zero body")
    points = np.asarray(mesh.vertices, dtype=float)
    if len(points) < 100 or not np.isfinite(points).all():
        return decline("Insufficient finite source vertices")
    band = max(2 * tolerance, .12)
    try:
        bounds = _stock(points, band)
        diagnostics["stock_bounds"] = list(bounds)
        is_upper = points[:, 2] > bounds[-1] + 2 * band
        upper = points[is_upper]
        keep, excluded = _curved_support(mesh, blocked_adjacency)
        support = points[is_upper & keep]
        diagnostics.update(blocked_pairs=0 if blocked_adjacency is None else len(blocked_adjacency),
                           excluded_boundary_vertices=excluded, higher_source_vertices=len(upper),
                           curved_fit_vertices=len(support))
        if len(support) < max(40, len(upper) // 2):
            return decline("Insufficient curved surface samples")
        if len(support) > 18000:
            support = support[np.linspace(0, len(support) - 1, 18000, dtype=int)]
        candidates = [
            _sphere_fit(support, bounds, band, tolerance),
            _fillet_fit(support, upper, bounds, band, tolerance),
        ]
        candidates = [candidate for candidate in candidates if candidate is not None]
        if not candidates:
            return decline("No supported analytic round feature")
        kind, error, params = min(candidates, key=lambda candidate: candidate[1])
        diagnostics.update(kind=kind, fit_q95_mm=error, parameters=params.tolist())
        if error > max(2 * tolerance, .15):
            return decline("The sampled round feature exceeds the fit allowance")
        result = _native_solid(kind, params, bounds, band)
        solids = result.Solids()
        if len(solids) != 1 or not BRepCheck_Analyzer(solids[0].wrapped, True, False, True).IsValid():
            return decline("The native candidate fails strict solid validation")
    except (ValueError, RuntimeError, ArithmeticError, np.linalg.LinAlgError, StdFail_NotDone) as exc:
        return decline(exc)
    diagnostics.update(supported=True, faces=len(solids[0].Faces()), volume_mm3=float(solids[0].Volume()))
    return solids[0].wrapped, diagnostics
