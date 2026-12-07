"""Direct source-plane measurements that do not interpolate across shoulders."""
import numpy as np


def radial_profile_at_z(mesh, z, angles):
    """Intersect source triangles with one plane, then measure radial rays.

    Supports a closed, star-shaped outer section about the local Z axis.
    Multiple distinct radial crossings are rejected rather than averaged.
    """
    section = mesh.section(plane_normal=[0, 0, 1], plane_origin=[0, 0, float(z)])
    if section is None:
        raise ValueError('Requested source plane has no section')
    segments = []
    for loop in section.discrete:
        if np.linalg.norm(loop[0] - loop[-1]) > 1e-6:
            raise ValueError('Source section is open')
        segments.extend(zip(loop[:-1, :2], loop[1:, :2]))
    if not segments:
        raise ValueError('Requested source plane has no closed section')
    points = np.array(segments)
    a, b = points[:, 0], points[:, 1] - points[:, 0]
    cross_ab = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
    radii = []
    for angle in angles:
        d = np.array([np.cos(angle), np.sin(angle)])
        denominator = d[0] * b[:, 1] - d[1] * b[:, 0]
        selected = abs(denominator) > 1e-12
        radius = cross_ab[selected] / denominator[selected]
        fraction = (a[selected, 0] * d[1] - a[selected, 1] * d[0]) / denominator[selected]
        hits = np.sort(radius[(radius > 0) & (fraction >= -1e-9) & (fraction <= 1 + 1e-9)])
        unique = hits[np.r_[True, np.diff(hits) > 1e-7]] if len(hits) else hits
        if len(unique) != 1:
            raise ValueError('Source section is not a single star-shaped radial boundary')
        radii.append(float(unique[0]))
    return np.array(radii)
