"""Fit a single-valued radial cavity wall to measured meridian profiles."""
import numpy as np
from scipy import sparse
from scipy.interpolate import BSpline, make_interp_spline

from mesh2cad.freeform import BSplineSurf


def _section_radii(profile, heights):
    radial, z = profile.T
    dz = np.diff(z)[:, None]
    crosses = (z[:-1, None] > heights) != (z[1:, None] > heights)
    fraction = np.divide(heights - z[:-1, None], dz, out=np.zeros(crosses.shape), where=dz != 0.)
    hits = radial[:-1, None] + fraction * np.diff(radial)[:, None]
    return np.min(np.where(crosses, hits, np.inf), axis=0), np.max(np.where(crosses, hits, -np.inf), axis=0)


def ordered_wall(inner, outer, phase, count, floor_height, shoulder, span, epsilon, target):
    """Retain the lip rail, recover an ordered wall, and meet the measured cavity floor."""
    heights = np.linspace(floor_height + epsilon, shoulder, 181)
    cavity = []
    exterior = []
    for profile, outside in zip(inner, outer):
        radius, z = profile.T
        near_floor = z < floor_height + .04 * span
        if not near_floor.any():
            raise ValueError("No measured return into the cavity floor.")
        near_wall = near_floor & (radius >= .9 * radius[near_floor].max())
        bottom = int(np.argmin(np.where(near_wall, z, np.inf)))
        if bottom == 0:
            raise ValueError("The inner wall does not extend to the measured floor.")
        lower, _ = _section_radii(profile[:bottom + 1], heights)
        wall = np.where(np.isfinite(lower), lower, radius[bottom])
        wall[-1] = radius[0]
        _, outer_radius = _section_radii(outside, heights)
        outer_radius[-1] = outside[-1, 0]
        cavity.append(wall)
        exterior.append(outer_radius)
    radii = np.array(cavity)
    outer_radii = np.array(exterior)
    typical_gap = float(np.median(outer_radii - radii))
    if not np.isfinite(outer_radii).all() or typical_gap <= 0:
        raise ValueError("The source does not define an ordered cavity inside the outer wall.")
    radii[:, :-1] = np.minimum(radii[:, :-1], outer_radii[:, :-1] - min(.2 * typical_gap, 3 * target))
    if radii.min() <= 0:
        raise ValueError("A cavity section reaches the profile axis.")

    # Match the angular basis used by the rolled rim. Each interior station
    # has constant height, so the wall cannot fold back on itself in height.
    heights[0] = floor_height
    z = heights[::-1].copy()
    radii = radii[:, ::-1]
    theta = 2 * np.pi * phase
    field = np.stack((radii * np.cos(theta)[:, None], radii * np.sin(theta)[:, None],
                      np.broadcast_to(z, radii.shape)), axis=-1)
    knots = np.arange(-3., count + 4) / count
    design = BSpline.design_matrix(phase, knots, 3).tocoo()
    periodic = sparse.csr_matrix((design.data, (design.row, design.col % count)),
                                 shape=(len(phase), count)).toarray()
    stations = np.einsum("ij,jvk->vik", np.linalg.pinv(periodic), field, optimize=True)
    stations[:, :, 2] = z[:, None]
    t = (z[0] - z) / (z[0] - z[-1])
    vertical = make_interp_spline(t, stations, axis=0)
    poles = vertical.c[:, np.arange(count + 3) % count].swapaxes(0, 1)
    curve = BSpline(knots, poles, 3, axis=0).insert_knot(0., 3).insert_knot(1., 3)
    start = curve.t.searchsorted(0.)
    end = curve.t.searchsorted(1., side="right")
    return BSplineSurf(curve.c[start:end-4], curve.t[start:end], vertical.t, 3)
