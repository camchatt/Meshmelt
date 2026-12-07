"""Analytic surface primitives and least-squares fitting.

Planes and spheres are fitted directly.  Cylinders, cones and tori are all
surfaces of revolution: their axis is found from the facet normals (every
normal line of a surface of revolution meets the axis), the points are then
mapped to (rho, z) profile coordinates where the profile is a vertical line
(cylinder), a slanted line (cone) or a circle (torus), and finally everything
is refined with Levenberg-Marquardt on true point-to-surface distances.
"""
from __future__ import annotations
import math
import numpy as np
from scipy.optimize import least_squares

SIMPLICITY = {"plane": 0, "cylinder": 1, "sphere": 2, "cone": 3, "torus": 4}


def unit(v):
    v = np.asarray(v, float)
    if v.ndim == 1:                                  # fast path: this is called a lot on single vectors
        n = math.sqrt(float(v @ v))
        return v / n if n > 0 else v.copy()
    n = np.sqrt(np.einsum("...i,...i->...", v, v))[..., None]
    return v / np.where(n == 0, 1, n)


def cross3(a, b):
    return np.array([a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]])


def perp_basis(a):
    a = unit(a)
    t = np.array([1.0, 0, 0]) if abs(a[0]) < 0.9 else np.array([0, 1.0, 0])
    e1 = unit(cross3(a, t))
    return e1, cross3(a, e1)


# ----------------------------------------------------------------- primitives

class Prim:
    kind = "?"

    def dist(self, P):           # signed distance, + along natural normal
        raise NotImplementedError

    def normal(self, P):         # natural unit normal
        raise NotImplementedError

    def params(self):
        raise NotImplementedError

    def dist_normal(self, P):
        return self.dist(P), self.normal(P)

    def __repr__(self):
        p = {k: (np.round(v, 4).tolist() if isinstance(v, np.ndarray) else round(v, 5)) for k, v in self.params().items()}
        return f"{self.kind}{p}"


class Plane(Prim):
    kind = "plane"

    def __init__(self, o, n):
        self.o, self.n = np.asarray(o, float), unit(n)

    def dist(self, P):
        return (np.asarray(P) - self.o) @ self.n

    def normal(self, P):
        return np.tile(self.n, (len(P), 1))

    def params(self):
        return {"point": self.o, "normal": self.n}


class Sphere(Prim):
    kind = "sphere"

    def __init__(self, c, r):
        self.c, self.r = np.asarray(c, float), float(r)

    def dist(self, P):
        return np.linalg.norm(np.asarray(P) - self.c, axis=1) - self.r

    def normal(self, P):
        return unit(np.asarray(P) - self.c)

    def dist_normal(self, P):
        rel = np.asarray(P) - self.c
        d = np.sqrt(np.einsum("ij,ij->i", rel, rel))
        return d - self.r, rel / np.where(d == 0, 1, d)[:, None]

    def params(self):
        return {"center": self.c, "radius": self.r}


class _Rev(Prim):
    """Surface of revolution about axis (o, a)."""

    def _rz(self, P):
        rel = np.asarray(P) - self.o
        z = rel @ self.a
        rad = rel - z[:, None] * self.a
        rho = np.sqrt(np.einsum("ij,ij->i", rad, rad))
        er = rad / np.where(rho == 0, 1, rho)[:, None]
        return rho, z, er


class Cylinder(_Rev):
    kind = "cylinder"

    def __init__(self, o, a, R):
        self.o, self.a, self.R = np.asarray(o, float), unit(a), float(R)

    def dist(self, P):
        rho, _, _ = self._rz(P)
        return rho - self.R

    def normal(self, P):
        return self._rz(P)[2]

    def dist_normal(self, P):
        rho, _, er = self._rz(P)
        return rho - self.R, er

    def params(self):
        return {"point": self.o, "axis": self.a, "radius": self.R}


class Cone(_Rev):
    """Apex at o + z0*a; rho = (z - z0) * tan(alpha)."""
    kind = "cone"

    def __init__(self, o, a, z0, alpha):
        self.o, self.a, self.z0, self.alpha = np.asarray(o, float), unit(a), float(z0), float(alpha)
        # same surface for alpha and alpha +/- pi (normal flips; callers re-derive orientation)
        self.alpha = (self.alpha + math.pi / 2) % math.pi - math.pi / 2
        if self.alpha < 0:                      # canonical: opens toward +a
            self.a, self.z0, self.alpha = -self.a, -self.z0, -self.alpha

    @property
    def apex(self):
        return self.o + self.z0 * self.a

    def dist(self, P):
        rho, z, _ = self._rz(P)
        return rho * math.cos(self.alpha) - (z - self.z0) * math.sin(self.alpha)

    def normal(self, P):
        _, _, er = self._rz(P)
        return unit(er * math.cos(self.alpha) - self.a * math.sin(self.alpha))

    def dist_normal(self, P):
        rho, z, er = self._rz(P)
        ca, sa = math.cos(self.alpha), math.sin(self.alpha)
        return rho * ca - (z - self.z0) * sa, unit(er * ca - self.a * sa)

    def params(self):
        return {"apex": self.apex, "axis": self.a, "semi_angle": self.alpha}


class Torus(_Rev):
    kind = "torus"

    def __init__(self, o, a, zc, R, r):
        self.o, self.a, self.zc, self.R, self.r = np.asarray(o, float), unit(a), float(zc), float(R), float(r)

    @property
    def center(self):
        return self.o + self.zc * self.a

    def dist(self, P):
        rho, z, _ = self._rz(P)
        return np.hypot(rho - self.R, z - self.zc) - self.r

    def normal(self, P):
        rho, z, er = self._rz(P)
        v = er * (rho - self.R)[:, None] + np.outer(z - self.zc, self.a)
        return unit(v)

    def dist_normal(self, P):
        rho, z, er = self._rz(P)
        v = er * (rho - self.R)[:, None] + (z - self.zc)[:, None] * self.a
        return np.hypot(rho - self.R, z - self.zc) - self.r, unit(v)

    def params(self):
        return {"center": self.center, "axis": self.a, "major": self.R, "minor": self.r}


# ----------------------------------------------------------------- fitting

def fit_plane(P):
    P = np.asarray(P, float)
    c = P.mean(0)
    _, _, vt = np.linalg.svd(P - c, full_matrices=False)
    return Plane(c, vt[-1])


def fit_sphere(P):
    P = np.asarray(P, float)
    A = np.hstack([2 * P, np.ones((len(P), 1))])
    b = (P ** 2).sum(1)
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    c = sol[:3]
    r2 = sol[3] + c @ c
    if not np.isfinite(r2) or r2 <= 0:
        return None
    s = Sphere(c, math.sqrt(r2))
    try:
        s = _refine_sphere(P, s.c, s.r)
    except Exception:
        pass
    return s


def axis_from_normals(C, N, W=None):
    """Axis line meeting all normal lines (Pottmann's linear-complex fit).

    Returns (point_on_axis, unit_direction) or None."""
    C, N = np.asarray(C, float), unit(N)
    if W is None:
        W = np.ones(len(C))
    L = np.hstack([np.cross(C, N), N])            # Pluecker (p x n, n)
    M = (L * W[:, None]).T @ L
    # condition sum (cbar.n + c.(p x n))^2 with |c| = 1:  x = (c, cbar)
    A, B, Ct = M[:3, :3], M[:3, 3:], M[3:, 3:]
    try:
        Ct_inv = np.linalg.pinv(Ct, rcond=1e-12)
    except np.linalg.LinAlgError:
        return None
    S = A - B @ Ct_inv @ B.T                      # eliminate cbar
    w, v = np.linalg.eigh(S)
    c = v[:, 0]
    cbar = -Ct_inv @ B.T @ c
    nc = np.linalg.norm(c)
    if nc < 1e-12:
        return None
    a = c / nc
    cbar = cbar / nc
    pitch = a @ cbar
    m = cbar - pitch * a                          # moment of the axis line
    o = np.cross(a, m)                            # closest axis point to origin
    return o, a


def _circle2d(x, y):
    A = np.column_stack([2 * x, 2 * y, np.ones_like(x)])
    sol, *_ = np.linalg.lstsq(A, x * x + y * y, rcond=None)
    cx, cy = sol[0], sol[1]
    r2 = sol[2] + cx * cx + cy * cy
    return cx, cy, math.sqrt(max(r2, 1e-30))


def lm_batch(resid_batch, x0, iters=25, xtol=1e-13, ftol=1e-7, target=None):
    """Small Levenberg-Marquardt whose Jacobian comes from one batched residual call.

    resid_batch(X) maps parameter rows X (m, k) to residual rows (m, n)."""
    x = np.asarray(x0, float).copy()
    k = len(x)
    r = resid_batch(x[None])[0]
    cost = float(r @ r)
    lam = 1e-3
    eye = np.eye(k)
    gain = 1.0
    hist = [cost]
    for it in range(iters):
        h = 1e-7 * np.maximum(1.0, np.abs(x))
        R = resid_batch(np.vstack([x, x + h[:, None] * eye]))
        J = ((R[1:] - R[0]) / h[:, None]).T          # (n, k)
        A = J.T @ J
        g = J.T @ r
        D = np.diag(np.diag(A)) + 1e-12 * eye
        improved = False
        for _ in range(8):
            try:
                dx = -np.linalg.solve(A + lam * D, g)
            except np.linalg.LinAlgError:
                lam *= 10; continue
            xn = x + dx
            rn = resid_batch(xn[None])[0]
            cn = float(rn @ rn)
            if np.isfinite(cn) and cn < cost:
                gain = (cost - cn) / max(cost, 1e-300)
                x, r, cost = xn, rn, cn
                lam = max(lam * 0.2, 1e-12)
                improved = True
                break
            lam *= 10
        if not improved or np.abs(dx).max() < xtol * max(1.0, np.abs(x).max()) or cost < 1e-30 or gain < ftol:
            break
        hist.append(cost)
        # hopeless: still far from the target and barely moving - a fit that won't be used anyway
        if target is not None and it >= 4 and np.abs(r).max() > 5 * target and hist[-1] > 0.5 * hist[-3]:
            break
    return x


def _refine_rev(kind, P, o, a, prof, target=None):
    """LM refinement of a surface of revolution. prof: cylinder [R], cone [z0, alpha], torus [zc, R, r]."""
    e1, e2 = perp_basis(a)
    P = np.asarray(P, float)

    def resid_batch(X):
        A = a[None] + X[:, :1] * e1[None] + X[:, 1:2] * e2[None]
        A = A / np.linalg.norm(A, axis=1, keepdims=True)
        O = o[None] + X[:, 2:3] * e1[None] + X[:, 3:4] * e2[None]
        rel = P[None] - O[:, None, :]                       # (m, n, 3)
        z = np.einsum("mnk,mk->mn", rel, A)
        rad = rel - z[..., None] * A[:, None, :]
        rho = np.sqrt(np.einsum("mnk,mnk->mn", rad, rad))
        if kind == "cylinder":
            return rho - X[:, 4:5]
        if kind == "cone":
            return rho * np.cos(X[:, 5:6]) - (z - X[:, 4:5]) * np.sin(X[:, 5:6])
        return np.hypot(rho - X[:, 5:6], z - X[:, 4:5]) - X[:, 6:7]

    x0 = np.r_[0, 0, 0, 0, prof].astype(float)
    try:
        x = lm_batch(resid_batch, x0, target=target)
    except Exception:
        x = x0
    aa = unit(a + x[0] * e1 + x[1] * e2)
    oo = o + x[2] * e1 + x[3] * e2
    if kind == "cylinder":
        return Cylinder(oo, aa, abs(x[4]))
    if kind == "cone":
        return Cone(oo, aa, x[4], x[5])
    return Torus(oo, aa, x[4], abs(x[5]), abs(x[6]))


def _refine_sphere(P, c, r):
    P = np.asarray(P, float)

    def rb(X):
        return np.linalg.norm(P[None] - X[:, None, :3], axis=2) - X[:, 3:4]
    x = lm_batch(rb, np.r_[c, r])
    return Sphere(x[:3], abs(x[3]))


def _make_rev(kind, o, a, prof):
    if kind == "cylinder":
        return Cylinder(o, a, abs(prof[0]))
    if kind == "cone":
        return Cone(o, a, prof[0], prof[1])
    return Torus(o, a, prof[0], abs(prof[1]), abs(prof[2]))


def _axis_point(C, N, a):
    """Point of an axis with known direction a: least-squares meet of the projected normal lines."""
    e1, e2 = perp_basis(a)
    c2 = np.column_stack([C @ e1, C @ e2])
    n2 = unit(np.column_stack([unit(N) @ e1, unit(N) @ e2]))
    A = len(n2) * np.eye(2) - n2.T @ n2
    b = c2.sum(0) - n2.T @ np.einsum("ij,ij->i", n2, c2)
    try:
        q = np.linalg.solve(A, b)
    except np.linalg.LinAlgError:
        return None
    if not np.all(np.isfinite(q)):
        return None
    return q[0] * e1 + q[1] * e2


def _axis_points(C, N, Ds):
    """_axis_point for many candidate directions at once: list of (point, unit direction)."""
    Ds = unit(np.asarray(Ds, float))
    T = np.where((np.abs(Ds[:, 0]) < 0.9)[:, None], np.array([1.0, 0, 0]), np.array([0, 1.0, 0]))
    E1 = unit(np.cross(Ds, T))
    E2 = np.cross(Ds, E1)
    c2 = np.stack([C @ E1.T, C @ E2.T], axis=-1)                  # (n, K, 2)
    Nn = unit(N)
    n2 = unit(np.stack([Nn @ E1.T, Nn @ E2.T], axis=-1))          # (n, K, 2)
    n = len(C)
    A = n * np.eye(2)[None] - np.einsum("nki,nkj->kij", n2, n2)
    b = c2.sum(0) - np.einsum("nki,nk->ki", n2, np.einsum("nki,nki->nk", n2, c2))
    det = A[:, 0, 0] * A[:, 1, 1] - A[:, 0, 1] * A[:, 1, 0]
    out = []
    for k in np.nonzero(np.abs(det) > 1e-12 * max(1.0, n * n))[0]:
        q = np.linalg.solve(A[k], b[k])
        if np.all(np.isfinite(q)):
            out.append((q[0] * E1[k] + q[1] * E2[k], Ds[k]))
    return out


def _screen_starts(kind, P, O, A):
    """Closed-form profile fit for every candidate axis at once.

    Returns (start error per axis, profile parameters per axis); unusable axes get error inf."""
    rel = P[None] - O[:, None, :]                                  # (K, n, 3)
    z = np.einsum("knj,kj->kn", rel, A)
    rad = rel - z[..., None] * A[:, None, :]
    rho = np.sqrt(np.einsum("knj,knj->kn", rad, rad))
    K = len(O)
    with np.errstate(all="ignore"):
        if kind == "cylinder":
            R = rho.mean(1)
            return np.abs(rho - R[:, None]).max(1), R[:, None]
        if kind == "cone":
            zm, rm = z.mean(1), rho.mean(1)
            dz = z - zm[:, None]
            szz = (dz * dz).sum(1)
            k = (dz * (rho - rm[:, None])).sum(1) / np.where(szz > 0, szz, 1)
            b = rm - k * zm
            valid = (np.ptp(z, axis=1) >= 1e-9) & (np.abs(k) >= 1e-6)
            k = np.where(valid, k, 1.0)
            z0, al = -b / k, np.arctan(k)
            e0 = np.abs(rho * np.cos(al)[:, None] - (z - z0[:, None]) * np.sin(al)[:, None]).max(1)
            e0 = np.where(valid & np.isfinite(e0), e0, np.inf)
            return e0, np.column_stack([z0, al])
        # torus: circle through the (rho, z) profile points, centred for conditioning
        rm, zm = rho.mean(1), z.mean(1)
        x, y = rho - rm[:, None], z - zm[:, None]
        M = np.stack([2 * x, 2 * y, np.ones_like(x)], axis=-1)    # (K, n, 3)
        MtM = np.einsum("kni,knj->kij", M, M)
        rhs = np.einsum("kni,kn->ki", M, x * x + y * y)
        MtM += 1e-14 * np.trace(MtM, axis1=1, axis2=2)[:, None, None] * np.eye(3)[None]
        try:
            sol = np.linalg.solve(MtM, rhs[..., None])[..., 0]
        except np.linalg.LinAlgError:
            return np.full(K, np.inf), np.zeros((K, 3))
        cx, cy = sol[:, 0], sol[:, 1]
        r = np.sqrt(np.maximum(sol[:, 2] + cx * cx + cy * cy, 1e-30))
        rc, zc = cx + rm, cy + zm
        e0 = np.abs(np.hypot(rho - rc[:, None], z - zc[:, None]) - r[:, None]).max(1)
        bad = ~np.isfinite(e0) | ~np.isfinite(rc) | (rc > 1e4) | (r > 1e4)
        return np.where(bad, np.inf, e0), np.column_stack([zc, rc, r])


def revolution_axes(C, N, W=None, axis=None, extra_axes=(), extra_dirs=()):
    """Build shared axis starts once for cylinder, cone and torus candidates."""
    cands = list(extra_axes)
    if C is not None and N is not None and len(extra_dirs):
        cands.extend(_axis_points(C, N, np.asarray(extra_dirs, float)))
    if axis is not None:
        cands.append(axis)
    else:
        ax = axis_from_normals(C, N, W)
        if ax is not None:
            cands.append(ax)
    ruled = list(cands)
    if axis is None:
        if N is not None and len(N) >= 2:
            # PCA of the normal cloud: normals of a cylinder/cone make a fixed angle with the axis
            Nn = unit(N)
            _, _, vt = np.linalg.svd(Nn - Nn.mean(0), full_matrices=False)
            a = vt[-1]
            q = _axis_point(C, Nn, a)
            if q is not None:
                ruled.append((q, a))
    return cands,ruled


def fit_revolution(kind, P, C=None, N=None, W=None, axis=None, screen=None, extra_axes=(), extra_dirs=(),
                   exact=1e-9, good=None, prepared_axes=None):
    """Fit revolution surfaces; optional starts reuse identical seed geometry.

    The screening, candidate order, nonlinear refinement and acceptance budgets
    remain unchanged. The shared starts are valid only for the same seed group
    and the same known-axis context.
    """
    P = np.asarray(P, float)
    if prepared_axes is None:
        prepared_axes=revolution_axes(C,N,W,axis,extra_axes,extra_dirs)
    cands=prepared_axes[1 if kind in ('cylinder','cone') else 0]
    if not cands or (kind == "torus" and len(P) < 6):
        return None
    O = np.array([np.asarray(o, float) for o, _ in cands])
    A = unit(np.array([np.asarray(a, float) for _, a in cands]))
    e0s, profs = _screen_starts(kind, P, O, A)
    ok = np.isfinite(e0s)
    if screen is not None:
        ok &= e0s <= screen
    idx = np.nonzero(ok)[0]
    if not len(idx):
        return None
    # only the most promising starts get the (expensive) refinement
    idx = idx[np.argsort(e0s[idx], kind="stable")[:2]]
    best = None
    for i in idx:
        e0, o, a, prof = float(e0s[i]), O[i], A[i], list(profs[i])
        st = _make_rev(kind, o, a, prof)
        if e0 < exact:
            prim, err = st, e0
        else:
            try:
                prim = _refine_rev(kind, P, o, a, prof, target=2 * good if good else None)
                err = float(np.abs(prim.dist(P)).max())
            except Exception:
                continue
            if not np.isfinite(err):
                continue
        if best is None or err < best[1]:
            best = (prim, err)
        if best[1] < max(exact, good or 0.0):
            break                                   # good enough: skip the runner-up start
    return best[0] if best else None


def refit(prim, P):
    """Refit a primitive of the same kind starting from its current parameters."""
    P = np.asarray(P, float)
    if prim.kind == "plane":
        return fit_plane(P)
    if prim.kind == "sphere":
        try:
            return _refine_sphere(P, prim.c, prim.r)
        except Exception:
            return prim
    if prim.kind == "cylinder":
        return _refine_rev("cylinder", P, prim.o, prim.a, [prim.R])
    if prim.kind == "cone":
        return _refine_rev("cone", P, prim.o, prim.a, [prim.z0, prim.alpha])
    if prim.kind == "torus":
        return _refine_rev("torus", P, prim.o, prim.a, [prim.zc, prim.R, prim.r])
    return prim
