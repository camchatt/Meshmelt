"""Smooth B-spline surfaces for mesh regions that are not planes, cylinders, cones, spheres or tori.

The region (a disk-like patch of triangles) is flattened with LSCM (least-squares
conformal map), and a bicubic B-spline surface is fitted to its vertices by
regularised least squares, adding control points until the fit is within
tolerance.
"""
from __future__ import annotations
import math
import numpy as np
from scipy.interpolate import BSpline
from scipy import sparse
from scipy.sparse.linalg import lsqr

from .fit import Prim, unit

MARGIN = 0.06


def _submesh(V, F):
    vids, inv = np.unique(F, return_inverse=True)
    return V[vids], inv.reshape(F.shape), vids


def _boundary_loops(F):
    """Boundary loops of a triangle set (lists of local vertex ids)."""
    he = {}
    for a, b, c in F:
        for u, v in ((a, b), (b, c), (c, a)):
            he[(u, v)] = True
    nxt = {}
    for (u, v) in he:
        if (v, u) not in he:
            nxt.setdefault(u, []).append(v)
    loops, seen = [], set()
    for s in list(nxt):
        for t in nxt[s]:
            if (s, t) in seen:
                continue
            loop, u, v = [s], s, t
            ok = True
            while True:
                seen.add((u, v))
                if v == s:
                    break
                loop.append(v)
                cand = [w for w in nxt.get(v, []) if (v, w) not in seen]
                if not cand:
                    ok = False; break
                u, v = v, cand[0]
                if len(loop) > len(F) * 3:
                    ok = False; break
            if ok:
                loops.append(loop)
    return loops


def flatten(V, F):
    """LSCM parameterisation of a disk-like patch; None if the patch is not a disk."""
    import igl
    loops = _boundary_loops(F)
    if len(loops) != 1:
        return None
    nv = len(V)
    ne = len({tuple(sorted(e)) for f in F for e in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0]))})
    if nv - ne + len(F) != 1:                       # Euler characteristic of a disk
        return None
    loop = np.array(loops[0])
    P = V[loop]
    d = np.linalg.norm(P[:, None] - P[None], axis=2)
    i, j = np.unravel_index(np.argmax(d), d.shape)
    b = np.array([loop[i], loop[j]], dtype=np.int64)
    bc = np.array([[0.0, 0.0], [1.0, 0.0]])
    res = igl.lscm(np.ascontiguousarray(V, float), np.ascontiguousarray(F, np.int64), b, bc)
    uv = res[0] if isinstance(res, tuple) else res
    if uv is None or not np.all(np.isfinite(uv)):
        return None
    # align to principal axes and normalise to the unit square
    c = uv.mean(0)
    _, _, vt = np.linalg.svd(uv - c, full_matrices=False)
    uv = (uv - c) @ vt.T
    lo, hi = uv.min(0), uv.max(0)
    span = np.maximum(hi - lo, 1e-12)
    # leave a margin: the surface reaches a little past the region, so its outline (and the
    # neighbours' edges) project onto the inside of the surface, not onto its rim
    return MARGIN + (1 - 2 * MARGIN) * (uv - lo) / span


def _knots(n, deg=3):
    inner = np.linspace(0, 1, n - deg + 1)
    return np.r_[[0.0] * deg, inner, [1.0] * deg]


def _design(uv, nu, nv, deg=3):
    ku, kv = _knots(nu, deg), _knots(nv, deg)
    u = np.clip(uv[:, 0], 0, 1 - 1e-12)
    v = np.clip(uv[:, 1], 0, 1 - 1e-12)
    Bu = BSpline.design_matrix(u, ku, deg).tocsr()
    Bv = BSpline.design_matrix(v, kv, deg).tocsr()
    rows = []
    # row-wise Kronecker product of the two basis rows
    Bu = Bu.toarray(); Bv = Bv.toarray()
    A = (Bu[:, :, None] * Bv[:, None, :]).reshape(len(u), nu * nv)
    return sparse.csr_matrix(A), ku, kv


def _smoother(nu, nv):
    """Second differences of the control net in both directions (thin-plate-like)."""
    idx = np.arange(nu * nv).reshape(nu, nv)
    rows, cols, vals = [], [], []
    r = 0
    for i in range(nu):
        for j in range(1, nv - 1):
            for k, w in ((j - 1, 1), (j, -2), (j + 1, 1)):
                rows.append(r); cols.append(idx[i, k]); vals.append(w)
            r += 1
    for j in range(nv):
        for i in range(1, nu - 1):
            for k, w in ((i - 1, 1), (i, -2), (i + 1, 1)):
                rows.append(r); cols.append(idx[k, j]); vals.append(w)
            r += 1
    return sparse.csr_matrix((vals, (rows, cols)), shape=(r, nu * nv))


class BSplineSurf(Prim):
    kind = "bspline"

    def __init__(self, ctrl, ku, kv, deg, uv_of=None, err=0.0):
        self.ctrl, self.ku, self.kv, self.deg = ctrl, ku, kv, deg
        self.err = err

    def eval(self, uv):
        A, _, _ = _design(uv, self.ctrl.shape[0], self.ctrl.shape[1], self.deg)
        return A @ self.ctrl.reshape(-1, 3)

    def params(self):
        return {"poles": list(self.ctrl.shape[:2]), "err": self.err}

    def __repr__(self):
        return f"bspline{self.ctrl.shape[:2]} err={self.err:.2e}"


def fit_bspline(V, F, tol, max_ctrl=28, deg=3, give_up=None, uv_override=None):
    """Fit a bicubic B-spline to a disk-like patch. Returns (surface, max_vertex_error) or None."""
    Vs, Fs, vids = _submesh(V, F)
    uv = flatten(Vs, Fs) if uv_override is None else np.asarray(uv_override,float)[vids]
    if uv is not None and (uv.shape!=(len(Vs),2) or not np.isfinite(uv).all()):raise ValueError('Invalid source-derived UV parameterization')
    if uv is None:
        return None
    n_pts = len(Vs)
    # besides the (exact) vertices, hold the surface near the facets in between - centroids and
    # edge midpoints, with a lower weight since the true surface bulges off its chords - or it is
    # free to wave between the vertices
    E = np.unique(np.sort(np.vstack([Fs[:, [0, 1]], Fs[:, [1, 2]], Fs[:, [2, 0]]]), axis=1), axis=0)
    uv_m = np.vstack([uv[Fs].mean(1), uv[E].mean(1)])
    X_m = np.vstack([Vs[Fs].mean(1), Vs[E].mean(1)])
    w_m = 0.3
    aspect = 1.0
    best = None
    n = 5
    while True:
        nu = max(deg + 1, min(max_ctrl, int(round(n * math.sqrt(aspect)))))
        nv = max(deg + 1, min(max_ctrl, int(round(n / math.sqrt(aspect)))))
        if nu * nv > max(16, 2 * n_pts):
            break
        A, ku, kv = _design(uv, nu, nv, deg)
        Am, _, _ = _design(uv_m, nu, nv, deg)
        S = _smoother(nu, nv)
        lam = 1e-4 * (A.multiply(A).sum() / max(S.multiply(S).sum(), 1))
        M = sparse.vstack([A, w_m * Am, math.sqrt(lam) * S]).tocsr()
        # normal equations: at most a few hundred unknowns, so a dense solve beats iterating
        MtM = (M.T @ M).toarray()
        rhs = M.T @ np.vstack([Vs, w_m * X_m, np.zeros((S.shape[0], 3))])
        try:
            ctrl = np.linalg.solve(MtM + 1e-12 * np.trace(MtM) / len(MtM) * np.eye(len(MtM)), rhs)
        except np.linalg.LinAlgError:
            ctrl = np.linalg.lstsq(MtM, rhs, rcond=None)[0]
        err_v = float(np.linalg.norm(A @ ctrl - Vs, axis=1).max())
        err_m = float(np.linalg.norm(Am @ ctrl - X_m, axis=1).max())
        # a chord point may sit off the true surface by the facet bulge: count half of it
        err = max(err_v, 0.5 * err_m)
        surf = BSplineSurf(ctrl.reshape(nu, nv, 3), ku, kv, deg, err=err)
        if best is None or err < best[1]:
            best = (surf, err)
        if err <= tol or (nu >= max_ctrl and nv >= max_ctrl):
            break
        if give_up is not None and n >= 9 and err > give_up:
            break                                   # hopeless at this size: let the caller split it
        n += 4
    if best is None:
        return None
    best[0].uv = uv
    best[0].vids = vids
    return best


def to_occ(surf):
    """Geom_BSplineSurface from a fitted BSplineSurf."""
    from OCP.Geom import Geom_BSplineSurface
    from OCP.TColgp import TColgp_Array2OfPnt
    from OCP.TColStd import TColStd_Array1OfReal, TColStd_Array1OfInteger
    from OCP.gp import gp_Pnt
    nu, nv = surf.ctrl.shape[:2]
    poles = TColgp_Array2OfPnt(1, nu, 1, nv)
    for i in range(nu):
        for j in range(nv):
            p = surf.ctrl[i, j]
            poles.SetValue(i + 1, j + 1, gp_Pnt(float(p[0]), float(p[1]), float(p[2])))

    def km(k):
        vals, mult = np.unique(np.round(k, 12), return_counts=True)
        a = TColStd_Array1OfReal(1, len(vals)); m = TColStd_Array1OfInteger(1, len(vals))
        for i, (x, c) in enumerate(zip(vals, mult)):
            a.SetValue(i + 1, float(x)); m.SetValue(i + 1, int(c))
        return a, m
    uk, um = km(surf.ku)
    vk, vm = km(surf.kv)
    return Geom_BSplineSurface(poles, uk, vk, um, vm, surf.deg, surf.deg)


def _is_disk(F):
    if len(F) == 0:
        return False
    loops = _boundary_loops(F)
    if len(loops) != 1:
        return False
    nv = len(np.unique(F))
    ne = len({tuple(sorted(e)) for f in F for e in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0]))})
    return nv - ne + len(F) == 1


def _components(seg, patches):
    S, out = set(patches), []
    while S:
        s0 = S.pop(); comp = [s0]; q = [s0]
        while q:
            p = q.pop()
            for nb in seg.padj[p]:
                if nb in S:
                    S.remove(nb); comp.append(nb); q.append(nb)
        out.append(comp)
    return out


def _split_disks(seg, patches, depth=0):
    """Cut a patch set into disk-shaped pieces (median cuts across its long direction)."""
    tris = np.concatenate([seg.ptris[p] for p in patches])
    if _is_disk(seg.F[tris]):
        return [list(patches)]
    if depth > 6 or len(patches) < 4:
        return None
    C = seg.pcent[patches]
    _, _, vt = np.linalg.svd(C - C.mean(0), full_matrices=False)
    t = (C - C.mean(0)) @ vt[0]
    med = float(np.median(t))
    out = []
    for side in ([p for p, x in zip(patches, t) if x < med], [p for p, x in zip(patches, t) if x >= med]):
        for comp in _components(seg, side):
            sub = _split_disks(seg, comp, depth + 1)
            if sub is None:
                return None
            out.extend(sub)
    return out


def _disk_pieces(seg, patches):
    """Greedy split of a patch set into disk-shaped pieces: grow from the biggest patch, adding a
    neighbour only if it joins along one contiguous boundary run (shared vertices = shared edges + 1),
    which keeps the piece a disk."""
    from collections import Counter
    left = set(patches)
    pieces = []
    def edges_of(p):
        F = seg.F[seg.ptris[p]]
        es = Counter(tuple(sorted(e)) for f in F for e in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])))
        return {e for e, c in es.items() if c == 1}           # boundary edges of the patch
    bcache = {}
    def bnd(p):
        if p not in bcache:
            bcache[p] = edges_of(p)
        return bcache[p]
    while left:
        s0 = max(left, key=lambda p: seg.parea[p])
        left.discard(s0)
        piece = [s0]
        pe = set(bnd(s0))                                      # piece boundary edges
        pv = {v for e in pe for v in e}
        grown = True
        while grown:
            grown = False
            for p in sorted({q for x in piece for q in seg.padj[x] if q in left}, key=lambda q: -seg.parea[q]):
                eb = bnd(p)
                se = len(eb & pe)
                sv = len({v for e in eb for v in e} & pv)
                if se >= 1 and sv == se + 1:
                    piece.append(p); left.discard(p)
                    pe ^= eb                                   # shared edges become interior
                    pv = {v for e in pe for v in e}
                    grown = True
        pieces.append(piece)
    return pieces


def _fit_pieces(seg, piece, tol_ff, tol_max, depth=0, max_depth=6):
    """Fit one B-spline to a disk-shaped piece; if it can't be fitted within tolerance, cut the
    piece in two across its longer direction and try the halves (recursively).
    Returns (smooth pieces [(patches, surface)], scrap patches)."""
    ntri = sum(len(seg.ptris[p]) for p in piece)
    if ntri < 8:
        return [], list(piece)
    tris = np.concatenate([seg.ptris[p] for p in piece])
    r = fit_bspline(seg.V, seg.F[tris], tol_ff, max_ctrl=20, give_up=30 * tol_max)
    if r is not None and r[1] <= tol_max:
        return [(list(piece), r[0])], []
    if depth >= max_depth or len(piece) < 4:
        return [], list(piece)
    # cut across the longer direction of the flattened piece (3D principal direction if no map)
    if r is not None and getattr(r[0], "uv", None) is not None:
        uv, vids = r[0].uv, r[0].vids
        pos = {int(v): i for i, v in enumerate(vids)}
        X = np.array([uv[[pos[int(v)] for v in seg.pverts[p]]].mean(0) for p in piece])
        axis = int(np.argmax(np.ptp(X, axis=0)))
        t = X[:, axis]
    else:
        C = seg.pcent[piece]
        _, _, vt = np.linalg.svd(C - C.mean(0), full_matrices=False)
        t = (C - C.mean(0)) @ vt[0]
    # weighted median: halves of equal area
    order = np.argsort(t)
    w = np.cumsum(seg.parea[np.asarray(piece)[order]])
    k = int(np.searchsorted(w, 0.5 * w[-1]))
    k = min(max(k, 1), len(piece) - 1)
    halves = [[piece[i] for i in order[:k]], [piece[i] for i in order[k:]]]
    smooth, scraps = [], []
    for h in halves:
        for comp in _components(seg, h):
            for sub in _disk_pieces(seg, comp):
                s, sc = _fit_pieces(seg, sub, tol_ff, tol_max, depth + 1, max_depth)
                smooth.extend(s); scraps.extend(sc)
    return smooth, scraps


def make_freeform(seg, regions, verbose=False, extra_seeds=()):
    """Replace clusters of leftover facets (plus tiny analytic fragments stuck to them) by B-spline faces.

    A cluster grows from unresolved facets (and regions the solid builder could not make faces for)
    across gently-bending boundaries, taking along tiny curved fragments - made-up local fits on a
    blend.  It is cut into disk-shaped pieces; each piece that a B-spline fits within tolerance
    becomes one smooth face, scraps become flat facets.  A cluster is only replaced when most of
    its area ends up on smooth faces."""
    from .segment import Region
    from .fit import fit_plane
    from collections import defaultdict
    rop = seg._region_of_patch(regions)
    total = float(seg.parea.sum())
    tol_ff = max(20 * seg.tol, 0.002)
    tol_max = max(5 * tol_ff, 0.01)
    nbr = defaultdict(set)
    for i, r in enumerate(regions):
        for p in r.patches:
            for q, (ang, _) in seg.padj[p].items():
                j = rop[q]
                if j != i and ang <= seg.a_bend:
                    nbr[i].add(j)
    area = np.array([seg.parea[list(r.patches)].sum() for r in regions])
    tiny = {i for i, r in enumerate(regions) if r.kind != "plane" and len(r.patches) < 60 and area[i] < 0.003 * total}
    extra = set(extra_seeds)
    member = lambda j: getattr(regions[j], "unresolved", False) or j in tiny or j in extra
    seeds = [i for i in range(len(regions)) if getattr(regions[i], "unresolved", False) or i in extra]
    taken, tried, new_regions = set(), set(), []
    for s0 in seeds:
        if s0 in taken or s0 in tried:
            continue
        cl, q = {s0}, [s0]
        while q:
            i = q.pop()
            for j in nbr[i]:
                if j not in cl and j not in taken and member(j):
                    cl.add(j); q.append(j)
        if len(cl) < 2 and s0 not in extra:
            continue
        pats = sorted(set().union(*[regions[i].patches for i in cl]))
        smooth, scraps = [], []
        for piece in _disk_pieces(seg, pats):
            s, sc = _fit_pieces(seg, piece, tol_ff, tol_max)
            smooth.extend(s); scraps.extend(sc)
        smooth_area = float(sum(seg.parea[pc].sum() for pc, _ in smooth))
        cl_area = seg.parea[pats].sum()
        if not smooth or smooth_area < 0.3 * cl_area:
            tried.update(cl)
            if verbose:
                print(f"  freeform cluster of {len(cl)} regions kept as is ({smooth_area / cl_area:.0%} fittable)")
            continue
        # smooth pieces replace what they cover; a region they don't touch stays as it was, the
        # uncovered rest of a region they cut through becomes flat facets
        covered = set().union(*[set(pc) for pc, _ in smooth])
        cut = {i for i in cl if regions[i].patches & covered}
        taken |= cut
        tried |= cl - cut
        for piece, surf in smooth:
            new_regions.append(Region("bspline", surf, set(piece), 1.0))
        nfac = 0
        for i in cut:
            for p in regions[i].patches - covered:
                pr = fit_plane(seg.V[seg.pverts[p]])
                new_regions.append(Region("plane", pr, {p}, float(np.sign(pr.n @ seg.pnormal[p]) or 1.0)))
                nfac += 1
        if verbose:
            print(f"  freeform: {len(cl)} regions -> {len(smooth)} smooth face(s) ({smooth_area / cl_area:.0%}), "
                  f"{nfac} facet(s), {len(cl - cut)} kept")
    if not new_regions:
        return regions
    return [r for i, r in enumerate(regions) if i not in taken] + new_regions
