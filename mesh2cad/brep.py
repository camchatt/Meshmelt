"""Turn segmented mesh regions into a B-rep solid.

Every pair of neighbouring regions shares one boundary curve.  Its mesh
vertices lie exactly on both surfaces, so the curve is fitted through them:
a line, a circle, or (rarely) an interpolating B-spline.  One TopoDS_Edge is
built per curve and reused by both faces, each face is made on its true
analytic surface bounded by those edges, and the faces are sewn into a solid.
Regions whose face cannot be built cleanly fall back to their flat facets so
the solid still closes.
"""
from __future__ import annotations
import math
import os
from collections import defaultdict
import numpy as np

from OCP.gp import gp_Pnt, gp_Dir, gp_Ax2, gp_Ax3, gp_Pln, gp_Vec
from OCP.Geom import (Geom_Plane, Geom_CylindricalSurface, Geom_ConicalSurface, Geom_SphericalSurface,
                      Geom_ToroidalSurface, Geom_Circle)
from OCP.GeomAPI import GeomAPI_Interpolate, GeomAPI_ProjectPointOnSurf
from OCP.TColgp import TColgp_HArray1OfPnt
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire, BRepBuilderAPI_Sewing,
                                BRepBuilderAPI_MakeSolid, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace)
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.TopoDS import TopoDS, TopoDS_Face, TopoDS_Shell, TopoDS_Vertex, TopoDS_Compound
from OCP.TopAbs import TopAbs_REVERSED, TopAbs_SHELL, TopAbs_FACE, TopAbs_EDGE
from OCP.TopExp import TopExp_Explorer
from OCP.ShapeFix import ShapeFix_Face, ShapeFix_Shell, ShapeFix_Solid, ShapeFix_Shape
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.GProp import GProp_GProps
from OCP.BRepGProp import BRepGProp, BRepGProp_Face
from OCP.GeomLProp import GeomLProp_SLProps
from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
from OCP.Interface import Interface_Static

from .fit import unit, perp_basis


def P(x):
    return gp_Pnt(float(x[0]), float(x[1]), float(x[2]))


def D(x):
    return gp_Dir(float(x[0]), float(x[1]), float(x[2]))


# ------------------------------------------------------------------ boundary graph

def _split_pinches(loop_v):
    """A boundary that passes a vertex twice (a hole touching the outline) becomes separate loops."""
    out, stack, pos = [], [], {}
    for v in loop_v:
        if v in pos:
            i = pos[v]
            sub = stack[i:]
            out.append(sub)
            for x in sub[1:]:
                pos.pop(x, None)
            stack = stack[:i + 1]
        else:
            pos[v] = len(stack)
            stack.append(v)
    out.append(stack)
    return [l for l in out if len(l) >= 2]


def boundary_chains(F, tri_region, nverts):
    """Region boundary loops expressed as chains between corner vertices.

    Boundaries are traced half-edge by half-edge; at a vertex where a region's
    boundary passes more than once (a pinch, e.g. a hole touching the outline)
    the way out is found by rotating around the vertex inside the same region,
    so every loop is kept.

    Returns chains: list of dict(verts=[...], regions=(a, b), closed=bool)
            loops:  dict region -> list of loops, each a list of (chain_id, forward)
    """
    he, he_tri = {}, {}
    for t, (a, b, c) in enumerate(F):
        r = tri_region[t]
        for u, v in ((a, b), (b, c), (c, a)):
            he[(u, v)] = r
            he_tri[(u, v)] = t
    label = {}
    out_of = defaultdict(list)          # (region, vertex) -> outgoing boundary half-edges
    for (u, v), r in he.items():
        o = he.get((v, u), -1)
        if o != r:
            label[(u, v)] = (r, o)
            out_of[(r, u)].append(v)

    def next_he(u, v):
        """Boundary half-edge leaving v in the same region sector as incoming (u, v)."""
        r = he[(u, v)]
        t = he_tri[(u, v)]
        for _ in range(64):
            a, b, c = F[t]
            w = {(a, b): c, (b, c): a, (c, a): b}[(u, v)]   # third vertex: t has (v, w) next
            if label.get((v, w)) is not None and label[(v, w)][0] == r:
                return w
            # (v, w) is interior to r: cross it into the neighbouring triangle (w, v, .)
            u, v = w, v
            t = he_tri.get((w, v))
            if t is None:
                return None
        return None

    vreg = defaultdict(set)
    for (u, v), (r, o) in label.items():
        vreg[u].update((r, o)); vreg[v].update((r, o))
    corner = {v for v, st in vreg.items() if len(st) >= 3}
    corner |= {u for (r, u), lst in out_of.items() if len(lst) > 1}

    chains, chain_of = [], {}
    loops = defaultdict(list)
    used = set()

    def emit(loop_v, r):
        n = len(loop_v)
        nb = [label[(loop_v[i], loop_v[(i + 1) % n])][1] for i in range(n)]
        cuts = [i for i in range(n) if loop_v[i] in corner or nb[i] != nb[i - 1]]
        closed_loop = not cuts
        if closed_loop:
            cuts = [0]
        segs = []
        for k, ci in enumerate(cuts):
            cj = cuts[(k + 1) % len(cuts)]
            if closed_loop:
                idx = list(range(n)) + [0]
            elif cj > ci:
                idx = list(range(ci, cj + 1))
            else:
                idx = list(range(ci, n)) + list(range(0, cj + 1))
            verts = [loop_v[i % n] for i in idx]
            key = (verts[0], verts[1])
            if key in chain_of:
                segs.append(chain_of[key]); continue
            rkey = (verts[1], verts[0])
            if rkey in chain_of:
                cid, fwd = chain_of[rkey]
                segs.append((cid, not fwd)); continue
            cid = len(chains)
            chains.append({"verts": verts, "regions": (r, nb[ci]), "closed": closed_loop})
            for a_, b_ in zip(verts[:-1], verts[1:]):
                chain_of[(a_, b_)] = (cid, True)
            segs.append((cid, True))
        loops[r].append(segs)

    by_region = defaultdict(list)
    for (u, v), (r, o) in label.items():
        by_region[r].append((u, v))
    for r, hes in by_region.items():
        hes.sort(key=lambda e: e[0] not in corner)       # prefer starting loops at corners
        for (s0, s1) in hes:
            if (s0, s1) in used:
                continue
            loop_v, ok = [], True
            u, v = s0, s1
            while True:
                used.add((u, v))
                loop_v.append(u)
                w = next_he(u, v)
                if w is None:
                    ok = False; break
                u, v = v, w
                if (u, v) == (s0, s1):
                    break
                if len(loop_v) > 3 * len(F):
                    ok = False; break
            if not ok or len(loop_v) < 2:
                continue
            for sub in _split_pinches(loop_v):
                if len(sub) >= 2:
                    emit(sub, r)
    return chains, loops, corner


# ------------------------------------------------------------------ curve fitting

def fit_chain(Pts, closed, tol):
    """Classify a chain of exact points: ('line',) ('circle', c, n, R) or ('spline',)."""
    Pts = np.asarray(Pts, float)
    if not closed and len(Pts) == 2:
        return ("line",)
    a, b = Pts[0], Pts[-1]
    if not closed and np.linalg.norm(b - a) > 0:
        d = unit(b - a)
        rel = Pts - a
        off = np.linalg.norm(rel - np.outer(rel @ d, d), axis=1)
        if off.max() < tol:
            return ("line",)
    if len(Pts) >= 3:
        c0 = Pts.mean(0)
        _, sv, vt = np.linalg.svd(Pts - c0, full_matrices=False)
        n = vt[-1]
        if np.abs((Pts - c0) @ n).max() < tol:
            e1, e2 = vt[0], vt[1]
            x, y = (Pts - c0) @ e1, (Pts - c0) @ e2
            A = np.column_stack([2 * x, 2 * y, np.ones_like(x)])
            sol, *_ = np.linalg.lstsq(A, x * x + y * y, rcond=None)
            cx, cy = sol[0], sol[1]
            R = math.sqrt(max(sol[2] + cx * cx + cy * cy, 0))
            res = np.abs(np.hypot(x - cx, y - cy) - R).max()
            if res < tol and R < 1e5:
                return ("circle", c0 + cx * e1 + cy * e2, n, R)
    return ("spline",)


class Builder:
    def __init__(self, mesh, regions, tol, verbose=False, relaxed=True):
        self.m, self.regions, self.tol, self.verbose = mesh, regions, tol, verbose
        self.relaxed = relaxed          # let B-spline faces carry the tolerance their edges need
        self.relaxed_used = {}          # region -> tolerance, for faces built only thanks to that
        self.V = np.array(mesh.vertices)
        self.F = np.array(mesh.faces)
        self.TC = np.array(mesh.triangles_center)
        self.AF = np.array(mesh.area_faces)
        self.FN = np.array(mesh.face_normals)
        self.B = BRep_Builder()
        self.report = {"faces_ok": 0, "faces_fallback": 0, "fallback_regions": []}
        from .fit import couple_revolution_supports
        self.regions, self.V, coupling = couple_revolution_supports(mesh, regions, tol)
        self.report['coupled_supports'] = coupling
        self._trace = {int(x) for x in os.environ.get("MESH2CAD_TRACE", "").split(",") if x.strip()}

    def build_and_write(self, path):
        """Reuse this build's successful STEP roundtrip; validate the exported file downstream.

        The cache lives only during this call. No geometry is changed between the
        successful roundtrip and copying its exact bytes to the requested output.
        """
        import tempfile
        import shutil
        from pathlib import Path
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mesh2cad-step-", dir=path.parent) as directory:
            self._roundtrip_cache_path = Path(directory) / "verified.step"
            self._roundtrip_cache_shape = None
            try:
                shape = self.build()
                getattr(self, 'progress', lambda stage, message: None)('write_step', 'Writing candidate STEP')
                reused = (self._roundtrip_cache_shape is not None
                          and shape.IsEqual(self._roundtrip_cache_shape)
                          and self._roundtrip_cache_path.is_file())
                if reused:
                    shutil.copyfile(self._roundtrip_cache_path, path)
                elif not write_step(shape, str(path)):
                    raise RuntimeError('STEP writer failed')
                self.report['serialized_step_reused'] = bool(reused)
                return shape
            finally:
                self._roundtrip_cache_path = None
                self._roundtrip_cache_shape = None

    # ---------------- vertices & edges
    def _vertex(self, vid):
        if vid not in self.vtx:
            v = TopoDS_Vertex()
            self.B.MakeVertex(v, P(self.V[vid]), self.vtol)
            self.vtx[vid] = v
        return self.vtx[vid]

    def _seg_edge(self, a, b):
        """Straight edge between two mesh vertices, shared by everyone who asks (a->b orientation)."""
        key = (min(a, b), max(a, b))
        e = self.seg_edges.get(key)
        if e is None:
            support=getattr(self,'_trim_support_edges',{}).get(key)
            if support is None:
                mk = BRepBuilderAPI_MakeEdge(self._vertex(key[0]), self._vertex(key[1]))
                e = mk.Edge() if mk.IsDone() else None
            else:
                e=self._source_uv_edge(key,support)
            self.seg_edges[key] = e
        if e is None:
            return None
        return e if a == key[0] else TopoDS.Edge_s(e.Reversed())

    def _densify(self, q, regs, closed, k=6):
        """Add points on the true intersection of the two neighbouring surfaces between mesh vertices,
        so a curve through them follows the real edge rather than wandering between sparse points."""
        a, b = regs
        if a < 0 or b < 0:
            return q
        pa, pb = self.regions[a].prim, self.regions[b].prim
        if pa.kind == "bspline" and pb.kind == "bspline":
            return q
        if pa.kind == "bspline" or pb.kind == "bspline":
            # one side analytic: put the extra points on it (the B-spline is within its own tolerance)
            an = pb if pa.kind == "bspline" else pa
            pts = list(q) + ([q[0]] if closed else [])
            out = [pts[0]]
            for p0, p1 in zip(pts[:-1], pts[1:]):
                for t in np.linspace(0, 1, k + 1)[1:-1]:
                    x = (1 - t) * p0 + t * p1
                    for _ in range(6):
                        x = x - an.dist(x[None])[0] * an.normal(x[None])[0]
                    out.append(x)
                out.append(p1)
            return np.array(out[:-1] if closed else out)
        # the true edge can't stand off a mesh edge by more than the facets bulge
        sag = 3 * max(self._sag(self.regions[a]), self._sag(self.regions[b])) + 10 * self.ctol
        bound = lambda p0, p1: min(0.25 * np.linalg.norm(p1 - p0), sag)
        pts = list(q) + ([q[0]] if closed else [])
        out = [pts[0]]
        for p0, p1 in zip(pts[:-1], pts[1:]):
            for t in np.linspace(0, 1, k + 1)[1:-1]:
                x = (1 - t) * p0 + t * p1
                for _ in range(8):
                    r = np.array([pa.dist(x[None])[0], pb.dist(x[None])[0]])
                    if np.abs(r).max() < 1e-9:
                        break
                    J = np.vstack([pa.normal(x[None])[0], pb.normal(x[None])[0]])
                    G = J @ J.T
                    if abs(np.linalg.det(G)) < 1e-6:          # nearly tangent surfaces: project on one
                        x = x - r[0] * J[0]
                    else:
                        x = x - J.T @ np.linalg.solve(G, r)
                if np.linalg.norm(x - ((1 - t) * p0 + t * p1)) < bound(p0, p1):
                    out.append(x)
            out.append(p1)
        if closed:
            out = out[:-1]
        return np.array(out)

    def _chain_kind(self, ch, pts, closed):
        """Line, circle or spline for a boundary chain.

        A few exact points always lie on *some* circle (any three do), so a circle is only accepted
        when points on the true intersection of the two neighbouring surfaces agree with it, or when
        the chain has many vertices of its own."""
        q = pts[:-1] if closed else pts
        if not closed and len(q) == 2:
            return ("line",)
        length = float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())
        if length < 50 * self.ctol:                     # below the tolerance scale: no shape to speak of
            k = fit_chain(q, False, 10 * self.ctol)
            return ("line",) if k[0] == "line" else ("spline",)
        k = fit_chain(q, closed, self.ctol)
        if k[0] != "circle":
            return k
        a, b = ch["regions"]
        for circle in self.report.get('coupled_supports',{}).get('support_intersection_circles',[]):
            if set(circle['regions']) != {a,b}:
                continue
            center=np.asarray(circle['center']);axis=np.asarray(circle['axis']);radius=circle['radius_mm']
            relative=q-center;axial=relative@axis
            residual=np.hypot(np.linalg.norm(relative-np.outer(axial,axis),axis=1)-radius,axial)
            if float(residual.max())<=self.tol:
                self.report.setdefault('support_derived_circles',[]).append(circle)
                return ('circle',center,axis,radius)
        if min(a,b) >= 0 and self.report.get('coupled_supports',{}).get('applied'):
            plane,rev = self.regions[a].prim,self.regions[b].prim
            if plane.kind != 'plane':
                plane,rev = rev,plane
            if plane.kind == 'plane' and rev.kind in ('cylinder','cone') and np.linalg.norm(np.cross(plane.n,rev.a)) <= 1e-12:
                height = float((plane.o-rev.o)@plane.n/(rev.a@plane.n))
                center = rev.o+height*rev.a
                radius = rev.R if rev.kind=='cylinder' else (height-rev.z0)*math.tan(rev.alpha)
                relative = q-center; axial = relative@rev.a
                residual = np.hypot(np.linalg.norm(relative-np.outer(axial,rev.a),axis=1)-radius,axial)
                if radius>0 and float(residual.max())<=self.tol:
                    self.report.setdefault('support_derived_circles',[]).append({
                        'regions':[int(a),int(b)],'center':center.tolist(),'axis':rev.a.tolist(),
                        'radius_mm':float(radius),'source_boundary_max_residual_mm':float(residual.max()),
                        'method':'Exact perpendicular plane/revolution support intersection'})
                    return ('circle',center,rev.a,radius)
        if self._analytic_pair(a, b) and not self._tangent(a, b, q):
            qd = self._densify(q, (a, b), closed)
            if len(qd) > len(q):
                c, n, R = k[1], unit(k[2]), k[3]
                rel = qd - c
                h = rel @ n
                off = np.hypot(np.linalg.norm(rel - np.outer(h, n), axis=1) - R, h)
                return k if off.max() <= 3 * self.ctol else ("spline",)
            return k if len(q) >= 4 else ("spline",)
        return k if len(q) >= 6 else ("spline",)

    def _tangent(self, a, b, q, deg=8.0):
        """Do the two surfaces meet (nearly) tangentially along these points?  There the intersection
        is ill-conditioned and points computed on it say little."""
        na = self.regions[a].prim.normal(q)
        nb = self.regions[b].prim.normal(q)
        c = np.abs((na * nb).sum(1))
        return bool(np.median(c) > math.cos(math.radians(deg)))

    def _analytic_pair(self, a, b):
        return a >= 0 and b >= 0 and self.regions[a].kind != "bspline" and self.regions[b].kind != "bspline"

    def _chain_edges(self, cid, fwd):
        """Edges of a boundary chain in the requested direction."""
        if cid in self.poly_chains:
            vids = self.chains[cid]["verts"]
            if not fwd:
                vids = vids[::-1]
            out = [self._seg_edge(a, b) for a, b in zip(vids[:-1], vids[1:])]
            return None if any(e is None for e in out) else out
        e = self._edge(cid)
        if e is None:
            if cid in self.poly_chains:              # no curve fits this chain: it is a polyline now
                return self._chain_edges(cid, fwd)
            return None
        return [e if fwd else TopoDS.Edge_s(e.Reversed())]

    def _edge(self, cid):
        if cid in self.edges:
            return self.edges[cid]
        ch = self.chains[cid]
        vids = ch["verts"]
        pts = self.V[vids]
        closed = ch["closed"] or (len(vids) > 3 and vids[0] == vids[-1])   # loop through one corner
        kind = self._chain_kind(ch, pts, closed)
        # if the preferred curve can't be built, fall back to a curve through the points themselves
        tries = [kind] + ([("spline",)] if kind[0] == "circle" else []) + \
                ([("spline_raw",)] if not (kind[0] == "line") else [])
        e, used = None, kind[0]
        nbsag = max([self._sag(self.regions[r]) for r in ch["regions"] if r >= 0] or [0.0])
        allowed = 3 * nbsag + 10 * self.ctol
        a, b = ch['regions']
        if kind[0] == 'spline' and min(a, b) >= 0 and all(self.regions[r].kind == 'cylinder' for r in (a, b)):
            from .intersections import closed_cylinder_edge
            first, _ = self._surface(self.regions[a]); second, _ = self._surface(self.regions[b])
            # A loop through a shared corner is not a free closed chain:
            # its vertex may belong to a third support, outside this adapter.
            shared, evidence = closed_cylinder_edge(first, second, pts, closed=bool(ch['closed']),
                                                    fit_budget=self.tol, chord_budget=allowed)
            evidence['regions'] = [int(a), int(b)]
            self.report.setdefault('shared_cylinder_intersections', []).append(evidence)
            if shared is not None:
                self.edges[cid] = shared
                self.edge_kind[cid] = 'spline'
                return shared
        for k in tries:
            try:
                e = self._make_curve_edge(k, ch, vids, pts, closed)
            except Exception:
                e = None
            # the true edge runs along the mesh boundary, off it by no more than the facets bulge:
            # a curve that wanders further (overshooting spline, wrong arc) is not it
            if e is not None and k[0] != "line" and self._off_polyline(e, pts) > allowed:
                e = None
            if e is not None:
                used = k[0]
                break
        if e is None:
            self.report.setdefault("edge_failures", 0)
            self.report["edge_failures"] += 1
            if len(vids) >= 2:
                self.poly_chains.add(cid)             # fall back to the boundary polyline itself
                used = "poly"
        self.edges[cid] = e
        self.edge_kind[cid] = used.replace("_raw", "")
        return e

    @staticmethod
    def _off_polyline(e, pts, n=32):
        """Largest distance from points along an edge to the polyline through pts."""
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        c = BRepAdaptor_Curve(e)
        us = np.linspace(c.FirstParameter(), c.LastParameter(), n)
        Q = np.array([[p.X(), p.Y(), p.Z()] for p in (c.Value(u) for u in us)])
        A, B = pts[:-1], pts[1:]
        d = B - A
        L2 = np.maximum((d * d).sum(1), 1e-30)
        t = np.clip(((Q[:, None] - A[None]) * d[None]).sum(2) / L2, 0, 1)
        R = A[None] + t[..., None] * d[None]
        return float(np.linalg.norm(Q[:, None] - R, axis=2).min(1).max())

    def _make_curve_edge(self, kind, ch, vids, pts, closed):
        v1 = self._vertex(vids[0]); v2 = self._vertex(vids[-1])
        if kind[0] == "line":
            mk = BRepBuilderAPI_MakeEdge(v1, v2)
        elif kind[0] == "circle":
            c, n, R = kind[1], unit(kind[2]), kind[3]
            # orient the circle so the chain runs in increasing parameter (summed turning, which also
            # works for a full loop, where start and middle point are opposite each other)
            rel = pts - c
            if (np.cross(rel[:-1], rel[1:]) @ n).sum() < 0:
                n = -n
            if ch["closed"]:
                # a free full circle: put its vertex on the standard seam of its axis, where
                # full-ring faces around the same axis put theirs, so everything lines up
                xdir = self._seam_x(n)
                v1 = v2 = TopoDS_Vertex()
                self.B.MakeVertex(v1, P(c + R * xdir), self.vtol)
            else:
                xdir = unit(pts[0] - c - ((pts[0] - c) @ n) * n)
                # the end vertices sit on the circle only up to the fit tolerance
                for vid, vx in ((vids[0], v1), (vids[-1], v2)):
                    rel = self.V[vid] - c
                    h = float(rel @ n)
                    d = math.hypot(np.linalg.norm(rel - h * n) - R, h)
                    if d > 10 * self.ctol:
                        return None
                    if d > 0.5 * BRep_Tool.Tolerance_s(vx):
                        self.B.UpdateVertex(vx, 2 * d)
            circ = Geom_Circle(gp_Ax2(P(c), D(n), D(xdir)), R)
            mk = BRepBuilderAPI_MakeEdge(circ, v1, v2)
        else:
            q = pts[:-1] if closed else pts
            if kind[0] == "spline":
                q = self._densify(q, ch["regions"], closed)
            # drop points closer together than the vertex tolerance (they upset the interpolation)
            keep = [0]
            for i in range(1, len(q)):
                if np.linalg.norm(q[i] - q[keep[-1]]) > 4 * self.vtol:
                    keep.append(i)
            if not closed and keep[-1] != len(q) - 1:
                keep[-1] = len(q) - 1
            q = q[keep]
            if len(q) < (3 if closed else 2):
                return None
            arr = TColgp_HArray1OfPnt(1, len(q))
            for i, p in enumerate(q):
                arr.SetValue(i + 1, P(p))
            itp = GeomAPI_Interpolate(arr, bool(closed), 1e-7)
            itp.Perform()
            if not itp.IsDone():
                return None
            mk = BRepBuilderAPI_MakeEdge(itp.Curve(), v1, v2)
        return mk.Edge() if mk.IsDone() else None

    # ---------------- surfaces
    def _surface(self, reg):
        # Shared pcurves are keyed by the exact support handle, not merely an
        # equivalent cylinder. Keep one support/frame for this build's region.
        if not hasattr(self, '_surface_cache'):
            self._surface_cache = {}
        if id(reg) not in self._surface_cache:
            self._surface_cache[id(reg)] = self._new_surface(reg)
        return self._surface_cache[id(reg)]

    def _new_surface(self, reg):
        """OpenCascade surface for a region plus the frame used, so (u, v) can be computed."""
        pr = reg.prim
        if pr.kind == "bspline":
            from .freeform import to_occ
            return to_occ(pr), None
        pts = self.V[np.unique(self.F[reg.tris])]
        if pr.kind == "plane":
            return Geom_Plane(gp_Pln(P(pr.o), D(pr.n))), None
        if pr.kind == "sphere":
            mean_n = unit((pts - pr.c).mean(0)) if np.linalg.norm((pts - pr.c).mean(0)) > 1e-9 else np.array([0, 0, 1.0])
            circ = self._cap_axis(reg, mean_n, closed_only=True)
            if circ is not None:                 # a cap or zone: axis through its bounding circle
                ax = circ
            elif self._covers_most_of_sphere(pr, pts, reg):
                ax = mean_n
            else:
                ax, _ = perp_basis(mean_n)      # small patch: poles away from it
            xd = -unit(np.cross(ax, np.cross(mean_n, ax))) if abs(mean_n @ ax) < 0.999 else self._seam_x(ax)
            fr = self._frame(pr.c, ax, xd)
            return Geom_SphericalSurface(gp_Ax3(P(pr.c), D(ax), D(fr["X"])), pr.r), fr
        # surfaces of revolution: seam on the far side of a partial region; for full rings
        # use one canonical seam per axis so neighbouring rings line up when sewn
        a = pr.a
        rel = pts - pr.o
        rad = rel - np.outer(rel @ a, a)
        md = rad.mean(0)
        ang = np.arctan2(rad @ perp_basis(a)[1], rad @ perp_basis(a)[0])
        pin = self._pinned_vertex(reg)
        full_azimuth = self._boundary_winds_axis(self.regions.index(reg), pr.o, a) or self._arc_range(ang)[2]
        if full_azimuth and pin is not None:
            q = self.V[pin] - pr.o
            xd = unit(q - (q @ a) * a)               # seam through the corner the loop is pinned at
        elif full_azimuth:
            xd = self._seam_x(a)
        else:
            xd = -unit(md) if np.linalg.norm(md) > 1e-9 * max(1, np.abs(rad).max()) else perp_basis(a)[0]
        if pr.kind == "cylinder":
            return Geom_CylindricalSurface(gp_Ax3(P(pr.o), D(a), D(xd)), pr.R), self._frame(pr.o, a, xd)
        if pr.kind == "cone":
            zref = float((rel @ a).mean())
            rref = (zref - pr.z0) * math.tan(pr.alpha)
            if rref <= 1e-6:
                zref = pr.z0 + 1.0; rref = math.tan(pr.alpha)
            O = pr.o + zref * a
            fr = self._frame(O, a, xd); fr["ang"] = pr.alpha
            return Geom_ConicalSurface(gp_Ax3(P(O), D(a), D(xd)), pr.alpha, rref), fr
        if pr.kind == "torus":
            R = pr.R
            if R < pr.r and pr.r - R < max(10 * self.ctol, 1e-4 * pr.r):
                R = pr.r          # a horn torus fitted a hair inside-out: snap, or STEP calls it a revolution
            fr = self._frame(pr.center, a, xd); fr["R"] = R
            return Geom_ToroidalSurface(gp_Ax3(P(pr.center), D(a), D(xd)), R, pr.r), fr
        raise ValueError(pr.kind)

    def _pinned_vertex(self, reg):
        ri = self.regions.index(reg)
        for loop in self.loops.get(ri, []):
            for cid, _ in loop:
                ch = self.chains[cid]
                if not ch["closed"] and len(ch["verts"]) > 3 and ch["verts"][0] == ch["verts"][-1]:
                    return ch["verts"][0]
        return None

    def _cap_axis(self, reg, mean_n, closed_only=False):
        ri = self.regions.index(reg)
        best = None
        for loop in self.loops.get(ri, []):
            for cid, _ in loop:
                ch = self.chains[cid]
                if closed_only and not ch["closed"]:
                    continue
                pts = self.V[ch["verts"][:-1] if ch["closed"] else ch["verts"]]
                k = fit_chain(pts, ch["closed"], self.ctol)
                if k[0] == "circle":
                    n = unit(k[2])
                    n = n if n @ mean_n >= 0 else -n
                    if best is None or n @ mean_n > best @ mean_n:
                        best = n
        if closed_only:
            return best
        return best if best is not None else mean_n

    def _inside_ok(self, face, reg, n=5):
        """Does the face actually cover the region (not the rest of the surface)?"""
        from OCP.BRepClass import BRepClass_FaceClassifier
        from OCP.TopAbs import TopAbs_IN, TopAbs_ON
        from OCP.gp import gp_Pnt2d
        surf = BRep_Tool.Surface_s(face)
        tris = reg.tris[np.argsort(-self.AF[reg.tris])[:max(n * 3, 15)]]
        rng = np.random.default_rng(0)
        pick = rng.choice(tris, size=min(n, len(tris)), replace=False)
        good = 0
        for t in pick:
            c = self.TC[t]
            proj = GeomAPI_ProjectPointOnSurf(P(c), surf)
            if proj.NbPoints() == 0:
                continue
            u, v = proj.LowerDistanceParameters()
            st = BRepClass_FaceClassifier(face, gp_Pnt2d(u, v), 1e-6).State()
            good += st in (TopAbs_IN, TopAbs_ON)
        return good >= max(1, (len(pick) + 1) // 2)

    def _seam_x(self,a):
        """Use an established stock transverse direction for free-ring seams."""
        a = unit(a)
        basis=self.report.get('coupled_supports',{}).get('stock_seam_basis')
        if basis is not None:
            primary,secondary=np.asarray(basis,float)
            for family,transverse in ((primary,secondary),(secondary,primary)):
                if np.linalg.norm(np.cross(a,family))<=1e-12:
                    return unit(transverse-(transverse@a)*a)
        return self._canon_x(a)

    @staticmethod
    def _canon_x(a):
        """Seam direction that depends only on the axis line, not on its sign."""
        a = unit(a)
        k = int(np.argmax(np.abs(a)))
        if a[k] < 0:
            a = -a
        return perp_basis(a)[0]

    @staticmethod
    def _frame(O, Z, X):
        Z = unit(Z); X = unit(X - (X @ Z) * Z)
        return {"O": np.asarray(O, float), "Z": Z, "X": X, "Y": np.cross(Z, X)}

    @staticmethod
    def _uv(kind, fr, Pts):
        rel = np.asarray(Pts) - fr["O"]
        x, y, z = rel @ fr["X"], rel @ fr["Y"], rel @ fr["Z"]
        u = np.mod(np.arctan2(y, x), 2 * math.pi)
        rho = np.hypot(x, y)
        if kind == "cylinder":
            v = z
        elif kind == "cone":
            v = z / math.cos(fr["ang"])
        elif kind == "sphere":
            v = np.arctan2(z, rho)
        else:
            v = np.mod(np.arctan2(z, rho - fr["R"]), 2 * math.pi)
        return u, v, rho

    @staticmethod
    def _arc_range(ang):
        """Smallest arc covering the angles: (start, end, full?) with end possibly > 2pi."""
        a = np.sort(np.mod(ang, 2 * math.pi))
        if len(a) > 1:                       # merge angles equal up to float noise
            keep = np.r_[True, np.diff(a) > 1e-6]
            a = a[keep]
            if len(a) > 1 and a[-1] - a[0] > 2 * math.pi - 1e-6:
                a = a[:-1]
        if len(a) < 2:
            return float(a[0]), float(a[0]), False
        gaps = np.diff(np.r_[a, a[0] + 2 * math.pi])
        k = int(np.argmax(gaps))
        if gaps[k] < 2.5 * np.median(gaps):
            return 0.0, 2 * math.pi, True
        start = a[(k + 1) % len(a)]
        end = a[k] + (2 * math.pi if k + 1 < len(a) and a[k] < start else 0)
        if end < start:
            end += 2 * math.pi
        return float(start), float(end), False

    def _boundary_winds_axis(self, ri, origin, axis):
        """A closed source boundary winding around the axis proves full azimuth.

        Vertex density is not coverage: nonuniformly sampled full circles can
        have a largest angular gap far above the median. Their topological
        winding must win over that point-spacing heuristic.
        """
        x, y = perp_basis(axis)
        for loop in self.loops.get(ri, []):
            points = self._loop_points(loop) - origin
            if len(points) < 3:
                continue
            radial = np.c_[points @ x, points @ y]
            norms = np.linalg.norm(radial, axis=1)
            if np.any(norms < 1e-9):
                continue  # A pole does not establish periodic coverage.
            radial /= norms[:, None]
            following = np.roll(radial, -1, axis=0)
            turns = np.arctan2(radial[:, 0] * following[:, 1] - radial[:, 1] * following[:, 0],
                              (radial * following).sum(axis=1))
            if abs(float(turns.sum())) > 1.5 * math.pi:
                return True
        return False

    def _rect_face(self, ri, reg, surf, fr):
        """Faces that are rectangles in (u, v) - bands, fillet patches, caps - built from the parameter range."""
        kind = reg.kind
        vids = np.unique(self.F[reg.tris])
        u, v, rho = self._uv(kind, fr, self.V[vids])
        periodic_v = kind == "torus"
        if periodic_v:
            v0, v1, vfull = self._arc_range(v)
            if vfull:
                return None
        else:
            v0, v1 = float(v.min()), float(v.max())
        u0, u1, ufull = self._arc_range(u)
        if self._boundary_winds_axis(ri, fr['O'], fr['Z']):
            u0, u1, ufull = 0.0, 2 * math.pi, True
            measured = self.report.setdefault('topological_full_azimuth_regions', [])
            if ri not in measured:
                measured.append(ri)
        # every boundary vertex must sit on one of the four iso-lines
        bverts = set()
        for loop in self.loops.get(ri, []):
            for cid, _ in loop:
                bverts.update(self.chains[cid]["verts"])
        if not bverts:
            return None
        bv = np.array(sorted(bverts))
        bu, bvv, brho = self._uv(kind, fr, self.V[bv])
        tol = 20 * self.ctol
        if kind == "sphere":
            # A nearby latitude ring may be a real port, not an undersampled
            # pole. Only extend an unbounded end; preserve any nondegenerate
            # source boundary at that latitude. Keep the existing snap window.
            lower_ring = bool(np.any((abs(bvv-v0)*reg.prim.r < tol) & (brho > tol)))
            upper_ring = bool(np.any((abs(bvv-v1)*reg.prim.r < tol) & (brho > tol)))
            expand_upper = bool(ufull and v1 > math.pi/2-.35 and not upper_ring)
            expand_lower = bool(ufull and v0 < -math.pi/2+.35 and not lower_ring)
            if expand_upper:v1=math.pi/2
            if expand_lower:v0=-math.pi/2
            self.report.setdefault('spherical_pole_boundaries',[]).append({
                'region':ri,'lower_boundary_preserved':lower_ring,'upper_boundary_preserved':upper_ring,
                'lower_extended_to_pole':expand_lower,'upper_extended_to_pole':expand_upper})
        def on_u(x):
            if ufull:
                return np.zeros(len(x), bool)
            d0 = np.abs(np.angle(np.exp(1j * (x - u0))))
            d1 = np.abs(np.angle(np.exp(1j * (x - u1))))
            return np.minimum(d0, d1) * np.maximum(brho, 1e-9) < tol
        if periodic_v:
            dv0 = np.abs(np.angle(np.exp(1j * (bvv - v0)))); dv1 = np.abs(np.angle(np.exp(1j * (bvv - v1))))
            scale = reg.prim.r
        else:
            dv0, dv1 = np.abs(bvv - v0), np.abs(bvv - v1)
            scale = reg.prim.r if kind == "sphere" else 1.0
        on_v = np.minimum(dv0, dv1) * scale < tol
        if not np.all(on_u(bu) | on_v):
            return None
        if periodic_v and v1 < v0:
            v1 += 2 * math.pi
        mf = BRepBuilderAPI_MakeFace(surf, u0, u1, v0, v1, 1e-7)
        if not mf.IsDone():
            return None
        return mf.Face()

    def _wire_list(self, ri):
        wires = []
        for loop in self.loops.get(ri, []):
            mw = BRepBuilderAPI_MakeWire()
            for cid, fwd in loop:
                es = self._chain_edges(cid, fwd)
                if es is None:
                    return None
                for e in es:
                    mw.Add(e)
            if not mw.IsDone():
                return None
            wires.append(mw.Wire())
        return wires

    def _touches_poly(self, ri):
        """Rect faces can't share these exact edges: polyline chains, and loops pinned at a corner."""
        for loop in self.loops.get(ri, []):
            for cid, _ in loop:
                ch = self.chains[cid]
                if cid in self.poly_chains or (not ch["closed"] and ch["verts"][0] == ch["verts"][-1]):
                    return True
        return False

    def _wire_face(self, surf, wires, prec=None):
        prec = prec or self.ctol
        face = TopoDS_Face()
        self.B.MakeFace(face, surf, 1e-7)
        for w in wires:
            self.B.Add(face, w)
        sff = ShapeFix_Face(face)
        sff.SetPrecision(prec)
        sff.SetMaxTolerance(20 * prec)
        self._gentle(sff.FixWireTool())
        sff.Perform()
        face = sff.Face()
        if face.IsNull():
            return None
        if not BRepCheck_Analyzer(face).IsValid():
            # (ShapeFix_Shape would 'fix' it by trimming and stretching edges the neighbours share)
            return None
        return face

    @staticmethod
    def _gentle(wt):
        """Wire fixing that leaves the shared edges' 3D geometry and topology alone (the edges belong
        to the neighbouring faces too; closing a 'gap' by stretching one would tear them)."""
        wt.FixGaps3dMode = 0
        wt.FixConnectedMode = 0
        wt.FixSmallMode = 0
        wt.ModifyGeometryMode = False         # e.g. tangent edges overlapping: fatten the vertex, don't cut
        wt.FixLackingMode = 0
        wt.FixNotchedEdgesMode = 0
        wt.FixTailMode = 0

    def _covers_most_of_sphere(self, pr, pts, reg=None):
        if reg is not None:                  # area-weighted: vertex density is uneven near poles
            w = self.AF[reg.tris]
            m = (unit(self.TC[reg.tris] - pr.c) * w[:, None]).sum(0) / w.sum()
        else:
            m = unit(pts - pr.c).mean(0)
        return np.linalg.norm(m) < 0.6       # directions spread widely: a cap or more

    # ---------------- faces
    def _region_area(self, reg):
        return float(self.AF[reg.tris].sum())

    def _face_area(self, f):
        g = GProp_GProps(); BRepGProp.SurfaceProperties_s(f, g)
        return g.Mass()

    def _orient(self, face, reg):
        """Flip the face if its normal disagrees with the mesh."""
        surf = BRep_Tool.Surface_s(face)
        tri = reg.tris[np.argmax(self.AF[reg.tris])]
        c = self.TC[tri]
        nm = self.FN[tri]
        proj = GeomAPI_ProjectPointOnSurf(P(c), surf)
        if proj.NbPoints() == 0:
            return face
        u, v = proj.LowerDistanceParameters()
        props = GeomLProp_SLProps(surf, u, v, 1, 1e-9)
        if not props.IsNormalDefined():
            return face
        n = props.Normal()
        nn = np.array([n.X(), n.Y(), n.Z()])
        if face.Orientation() == TopAbs_REVERSED:
            nn = -nn
        if nn @ nm < 0:
            face = TopoDS.Face_s(face.Reversed())
        return face

    def _loop_points(self, loop):
        pts = []
        for cid, fwd in loop:
            v = self.chains[cid]["verts"]
            v = v if fwd else v[::-1]
            pts.extend(v[:-1])
        return self.V[pts]

    def _plane_face(self, ri, reg, surf):
        """Planar face with the outline chosen by area (robust to holes touching the outline)."""
        loops = self.loops.get(ri, [])
        wires = self._wire_list(ri)
        if not wires or len(wires) != len(loops):
            return None
        n = reg.prim.n
        e1, e2 = perp_basis(n)
        areas = []
        for loop in loops:
            q = self._loop_points(loop)
            x, y = q @ e1, q @ e2
            areas.append(0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))
        k = int(np.argmax(np.abs(areas)))
        # outline counter-clockwise about the plane normal, holes clockwise
        def oriented(i, ccw):
            w = wires[i]
            return w if (areas[i] > 0) == ccw else TopoDS.Wire_s(w.Reversed())
        mf = BRepBuilderAPI_MakeFace(surf, oriented(k, True), True)
        if not mf.IsDone():
            return None
        for i in range(len(wires)):
            if i != k:
                mf.Add(oriented(i, False))
        if not mf.IsDone():
            return None
        f = mf.Face()
        if not BRepCheck_Analyzer(f).IsValid():
            sff = ShapeFix_Face(f); sff.SetPrecision(self.ctol); sff.SetMaxTolerance(20 * self.ctol)
            self._gentle(sff.FixWireTool()); sff.Perform()
            f = sff.Face()
            if f.IsNull() or not BRepCheck_Analyzer(f).IsValid():
                return None
        return f

    def _geom_ok(self, face, reg):
        """Sample the built face and check it really lies on the region's triangles."""
        import igl
        from OCP.BRepMesh import BRepMesh_IncrementalMesh
        from OCP.TopLoc import TopLoc_Location
        if reg.kind == "bspline":
            base = max(5 * reg.prim.err, 0.02)
            if self.relaxed:
                base = max(base, 1.5 * self._bs_gap(self.regions.index(reg), reg))
        else:
            base = max(3 * self._sag(reg) + 5 * self.ctol, 0.01)
        # the face's edges are true curves: near them it may stand off the mesh polygon by the
        # neighbouring curved faces' facet bulge
        ri = self.regions.index(reg)
        nb_sag = 0.0
        for loop in self.loops.get(ri, []):
            for cid, _ in loop:
                for rj in self.chains[cid]["regions"]:
                    if rj >= 0 and rj != ri:
                        nb_sag = max(nb_sag, self._sag(self.regions[rj]))
        base += 1.5 * nb_sag
        defl = 0.25 * base                       # the face's own sampling error, allowed on top
        thr = base + defl
        BRepMesh_IncrementalMesh(face, defl, False, 0.2, True)
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None or tri.NbTriangles()==0:
            # A topologically valid wire may still cross itself in UV. Do not
            # accept an unmeasurable face: repair the shared source boundaries
            # on both neighbours, or retain the source facets if repair fails.
            crossings=self._crossing_trim_chains(face,ri)
            # Preserve an established analytic/analytic intersection when its
            # neighbour is a fitted blend boundary; only that blend needs repair.
            blends={cid for cid in crossings if any(r>=0 and self.regions[r].kind=='bspline'
                                                    for r in self.chains[cid]['regions'])}
            if blends:crossings=blends
            if crossings and reg.kind!='bspline':
                self._trim_polyline_requests.update(crossings)
                for cid in crossings:self._trim_support_for_chain[cid]=ri
                self.report.setdefault('trim_boundary_repairs',[]).append({
                    'region':ri,'kind':reg.kind,'chains':sorted(crossings),
                    'reason':'Unmeshable trim has intersecting pcurves',
                    'replacement':'shared source-derived UV polysegments; analytic support retained'})
            return False
        tr = loc.Transformation()
        pts = []
        nn = tri.NbNodes()
        for j in range(1, nn + 1, max(1, nn // 300)):
            q = tri.Node(j).Transformed(tr); pts.append((q.X(), q.Y(), q.Z()))
        for j in range(1, tri.NbTriangles() + 1, max(1, tri.NbTriangles() // 300)):
            a, b, c = tri.Triangle(j).Get()
            qa, qb, qc = (tri.Node(k).Transformed(tr) for k in (a, b, c))
            pts.append(((qa.X() + qb.X() + qc.X()) / 3, (qa.Y() + qb.Y() + qc.Y()) / 3, (qa.Z() + qb.Z() + qc.Z()) / 3))
        if getattr(self, "_tree", None) is None:          # one lookup tree for the whole mesh
            self._tree = igl.AABB()
            self._F64 = self.F.astype(np.int64)
            # CAD boundary vertices may be projected later; keep the geometry
            # reference and its spatial index on the immutable source mesh.
            self._geometry_reference_vertices = np.array(self.m.vertices)
            self._tree.init(self._geometry_reference_vertices, self._F64)
        d2 = self._tree.squared_distance(self._geometry_reference_vertices, self._F64, np.array(pts, float))[0]
        return float(np.sqrt(d2.max())) <= thr

    def _crossing_trim_chains(self,face,ri):
        """Identify crossing fitted edges without changing the face or its neighbours."""
        from OCP.Geom2d import Geom2d_TrimmedCurve
        from OCP.Geom2dAPI import Geom2dAPI_InterCurveCurve
        candidates=[]
        for loop in self.loops.get(ri,[]):
            for cid,_ in loop:
                if cid in self.poly_chains:continue
                edge=self.edges.get(cid)
                if edge is None:continue
                try:
                    curve=BRep_Tool.CurveOnSurface_s(edge,face,0.,0.)
                    if curve is None:continue
                    first,last=BRep_Tool.Range_s(edge,face)
                    trimmed=Geom2d_TrimmedCurve(curve,first,last)
                    ends=(trimmed.Value(first),trimmed.Value(last))
                    candidates.append((cid,trimmed,ends))
                except Exception:continue
        crossings=set();uv_tol=1e-7
        for i,(cid,curve,ends) in enumerate(candidates):
            for other,second,other_ends in candidates[:i]:
                if cid==other:continue
                try:
                    hits=Geom2dAPI_InterCurveCurve(curve,second,uv_tol)
                    crossed=hits.NbSegments()>0
                    for k in range(1,hits.NbPoints()+1):
                        point=hits.Point(k)
                        shared_endpoint=(min(point.Distance(p) for p in ends)<=uv_tol
                                         and min(point.Distance(p) for p in other_ends)<=uv_tol)
                        if not shared_endpoint:crossed=True
                    if crossed:crossings.update((cid,other))
                except Exception:continue
        return crossings

    def _prepare_trim_support_edges(self,chains):
        """Project only the affected CAD construction vertices within the fit budget."""
        origins=getattr(self,'_trim_projection_origins',{})
        self._trim_projection_origins=origins
        for cid in sorted(chains):
            ri=self._trim_support_for_chain.get(cid)
            if ri is None:continue
            surface,_=self._surface(self.regions[ri])
            vids=self.chains[cid]['verts']
            for vid in dict.fromkeys(vids):
                before=self.V[vid].copy()
                origin=origins.setdefault(vid,before.copy())
                projection=GeomAPI_ProjectPointOnSurf(P(before),surface)
                if projection.NbPoints()==0:raise RuntimeError('Cannot project repaired trim vertex onto its support')
                u,v=projection.LowerDistanceParameters();point=surface.Value(u,v)
                after=np.array([point.X(),point.Y(),point.Z()]);move=float(np.linalg.norm(after-origin))
                budget=10*self.ctol  # Existing analytic-curve endpoint budget (_make_curve_edge).
                if move>budget+1e-9:raise RuntimeError(f'Trim vertex {vid} projection {move:.6g} mm exceeds existing curve budget {budget:.6g} mm')
                self.V[vid]=after
                if vid in self.vtx:
                    self.B.UpdateVertex(self.vtx[vid],P(after),max(BRep_Tool.Tolerance_s(self.vtx[vid]),2*move))
                self.report.setdefault('trim_vertex_projections',[]).append({
                    'region':ri,'vertex':int(vid),'displacement_mm':move,'allowed_mm':budget})
            for a,b in zip(vids[:-1],vids[1:]):
                key=(min(a,b),max(a,b));self._trim_support_edges[key]=ri
                self.seg_edges.pop(key,None)

    def _source_uv_edge(self,key,ri):
        """A no-overshoot source segment lifted to its exact analytic support."""
        from OCP.gp import gp_Pnt2d
        from OCP.GCE2d import GCE2d_MakeSegment
        from OCP.BRepLib import BRepLib
        surface,_=self._surface(self.regions[ri]);uv=[]
        for vid in key:
            projection=GeomAPI_ProjectPointOnSurf(P(self.V[vid]),surface)
            if projection.NbPoints()==0:return None
            uv.append(np.array(projection.LowerDistanceParameters()))
        for axis,periodic,period in ((0,surface.IsUPeriodic(),surface.UPeriod if surface.IsUPeriodic() else None),
                                     (1,surface.IsVPeriodic(),surface.VPeriod if surface.IsVPeriodic() else None)):
            if periodic:
                span=period();uv[1][axis]-=round((uv[1][axis]-uv[0][axis])/span)*span
        curve=GCE2d_MakeSegment(gp_Pnt2d(*uv[0]),gp_Pnt2d(*uv[1])).Value()
        mk=BRepBuilderAPI_MakeEdge(curve,surface,self._vertex(key[0]),self._vertex(key[1]))
        if not mk.IsDone():return None
        edge=mk.Edge()
        if not BRepLib.BuildCurve3d_s(edge,1e-9):return None
        return edge

    def _repair_trim_parameters(self):
        """Synchronize repaired shared-edge pcurves after both faces own them."""
        from OCP.BRepLib import BRepLib
        done=getattr(self,'_parameterized_trim_edges',set())
        self._parameterized_trim_edges=done
        chains={cid for item in self.report.get('trim_boundary_repairs',[]) for cid in item['chains']}
        records=[]
        for cid in sorted(chains & self.poly_chains):
            owners=[r for r in self.chains[cid]['regions'] if r>=0]
            budget=min(max(20*self.ctol,2*self._sag(self.regions[r])+10*self.ctol) for r in owners)
            for edge in self._chain_edges(cid,True) or []:
                key=hash(edge)
                if key in done:continue
                geometry=self._edge_geo(edge);before=BRep_Tool.Tolerance_s(edge)
                self.B.SameParameter(edge,False)
                BRepLib.SameParameter_s(edge,1e-7)
                after=BRep_Tool.Tolerance_s(edge);updated=self._edge_geo(edge)
                shift=float(np.max(np.linalg.norm(updated[3]-geometry[3],axis=1))) if geometry and updated else float('inf')
                if after>budget or shift>1e-10:
                    raise RuntimeError('Shared trim parameter repair exceeded its geometry/tolerance budget')
                records.append({'chain':cid,'before_tolerance_mm':before,'after_tolerance_mm':after,
                                'allowed_tolerance_mm':budget,'curve_change_mm':shift})
                done.add(key)
        if records:self.report.setdefault('trim_parameter_repairs',[]).extend(records)

    @staticmethod
    def _edge_geo(e):
        """3D curve, its range and three points on it: enough to notice and undo in-place edits."""
        try:
            c = BRep_Tool.Curve_s(e, 0.0, 0.0)
            f, l = BRep_Tool.Range_s(e)
            if c is None:
                return None
            pts = np.array([[p.X(), p.Y(), p.Z()] for p in (c.Value(f), c.Value(0.5 * (f + l)), c.Value(l))])
            return c, f, l, pts
        except Exception:
            return None

    def _geo_changed(self):
        """Shared edges whose 3D geometry was edited in place since the snapshot."""
        from OCP.GeomAPI import GeomAPI_ProjectPointOnCurve
        out = []
        for e, g in self._geo_snap:
            if g is None:
                continue
            now = self._edge_geo(e)
            if now is None:
                out.append((e, g)); continue
            if np.abs(now[3] - g[3]).max() <= 1e-9:
                continue
            # a new parametrisation of the same curve is harmless: same ends, old middle still on it
            ends_same = max(np.linalg.norm(now[3][0] - g[3][0]), np.linalg.norm(now[3][2] - g[3][2])) <= 1e-7
            mid_on = False
            if ends_same:
                pr = GeomAPI_ProjectPointOnCurve(P(g[3][1]), now[0], now[1], now[2])
                mid_on = pr.NbPoints() > 0 and pr.LowerDistance() <= 1e-7
            if not (ends_same and mid_on):
                if self.verbose and self._trace:
                    print(f"    [trace] shared edge changed: ends moved {np.linalg.norm(now[3][[0, 2]] - g[3][[0, 2]], axis=1)}")
                out.append((e, g))
        return out

    def _restore_geo(self, changed):
        for e, (c, f, l, _) in changed:
            self.B.UpdateEdge(e, c, BRep_Tool.Tolerance_s(e))
            self.B.Range(e, f, l)

    def _snapshot_tol(self, ri):
        """Tolerances of the shared vertices/edges an attempt may touch (ShapeFix inflates them in place)."""
        from OCP.TopAbs import TopAbs_VERTEX, TopAbs_EDGE
        snap = []
        self._geo_snap = []
        for loop in self.loops.get(ri, []):
            for cid, _ in loop:
                es = [self.edges.get(cid)] if cid not in self.poly_chains else \
                    [self.seg_edges.get((min(a, b), max(a, b))) for a, b in
                     zip(self.chains[cid]["verts"][:-1], self.chains[cid]["verts"][1:])]
                for e in es:
                    if e is None:
                        continue
                    snap.append((e, BRep_Tool.Tolerance_s(e), TopAbs_EDGE))
                    self._geo_snap.append((e, self._edge_geo(e)))
                    ex = TopExp_Explorer(e, TopAbs_VERTEX)
                    while ex.More():
                        v = TopoDS.Vertex_s(ex.Current())
                        snap.append((v, BRep_Tool.Tolerance_s(v), TopAbs_VERTEX))
                        ex.Next()
        return snap

    @staticmethod
    def _restore_tol(snap):
        from OCP.ShapeFix import ShapeFix_ShapeTolerance
        st = ShapeFix_ShapeTolerance()
        for shp, tol, kind in snap:
            st.SetTolerance(shp, tol, kind)

    def _sag(self, reg):
        """Largest chord bulge of a region's facets against its own surface."""
        if not hasattr(self, "_sag_cache"):
            self._sag_cache = {}
        key = id(reg)
        if key not in self._sag_cache:
            if reg.kind in ("plane",):
                v = 0.0
            elif reg.kind == "bspline":
                v = float(reg.prim.err)
            else:
                v = float(np.abs(reg.prim.dist(self.TC[reg.tris])).max())
            self._sag_cache[key] = v
        return self._sag_cache[key]

    def _make_face(self, ri, reg):
        for loop in self.loops.get(ri, []):           # make sure the shared edges exist before snapshotting
            for cid, fwd in loop:
                self._chain_edges(cid, fwd)
        snap = self._snapshot_tol(ri)
        f, why = self._make_face_inner(ri, reg)
        changed = self._geo_changed()
        if changed:
            # building this face bent edges its neighbours share: undo that and count the face as failed
            self._restore_geo(changed)
            f, why = None, f"edited {len(changed)} shared edge(s)"
        if f is not None:
            # a face that only holds together by fattening its (shared) vertices and edges would spoil
            # its neighbours too: count it as failed
            lim = strict = max(20 * self.ctol, 2 * self._sag(reg) + 10 * self.ctol)
            if reg.kind == "bspline" and self.relaxed:
                # a fitted patch and its neighbours' boundary curves really are apart by up to the
                # neighbouring facets' bulge: the edges need that much tolerance, within reason
                diag = float(np.linalg.norm(self.m.bounds[1] - self.m.bounds[0]))
                lim = max(lim, min(max(0.05, 1e-3 * diag), 1.5 * self._bs_gap(ri, reg) + 5 * self.ctol))
            mt = self._max_tol(f, {hash(s): t for s, t, _ in snap})
            if strict < mt <= lim:
                self.relaxed_used[ri] = mt            # only made it thanks to the looser rule
            else:
                self.relaxed_used.pop(ri, None)
            if mt > lim:
                if ri in self._trace:
                    self._explain_tol(f, lim, {hash(s): t for s, t, _ in snap}, ri)
                f, why = None, f"tolerance {mt:.1e}"
        if f is None:
            self._restore_tol(snap)                   # a failed attempt must not leave inflated tolerances
        if ri in self._trace:
            npoly = sum(1 for loop in self.loops.get(ri, []) for cid, _ in loop if cid in self.poly_chains)
            print(f"  [trace] region {ri} {reg.kind}: {why} (poly chains {npoly})")
        return f, why

    def _explain_tol(self, f, lim, before, ri):
        from OCP.TopAbs import TopAbs_VERTEX, TopAbs_EDGE
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        seg_keys = {hash(e): k for k, e in self.seg_edges.items() if e is not None}
        chain_of_edge = {hash(e): cid for cid, e in self.edges.items() if e is not None}
        for kind, cast in ((TopAbs_VERTEX, TopoDS.Vertex_s), (TopAbs_EDGE, TopoDS.Edge_s)):
            ex = TopExp_Explorer(f, kind)
            while ex.More():
                s = cast(ex.Current()); ex.Next()
                x = BRep_Tool.Tolerance_s(s)
                if x > lim:
                    if kind == TopAbs_VERTEX:
                        p = BRep_Tool.Pnt_s(s); where = f"vertex at {[round(p.X(), 3), round(p.Y(), 3), round(p.Z(), 3)]}"
                        ee = TopExp_Explorer(f, TopAbs_EDGE)
                        while ee.More():
                            e = TopoDS.Edge_s(ee.Current()); ee.Next()
                            ev = TopExp_Explorer(e, TopAbs_VERTEX)
                            touch = False
                            while ev.More():
                                touch |= ev.Current().IsSame(s); ev.Next()
                            if not touch:
                                continue
                            c = BRepAdaptor_Curve(e)
                            q0, q1 = c.Value(c.FirstParameter()), c.Value(c.LastParameter())
                            d0, d1 = p.Distance(q0), p.Distance(q1)
                            from OCP.BRepAdaptor import BRepAdaptor_Curve2d
                            from OCP.BRep import BRep_Tool as BT
                            surf = BT.Surface_s(f)
                            try:
                                c2 = BRepAdaptor_Curve2d(e, f)
                                uv0, uv1 = c2.Value(c2.FirstParameter()), c2.Value(c2.LastParameter())
                                s0, s1 = surf.Value(uv0.X(), uv0.Y()), surf.Value(uv1.X(), uv1.Y())
                                pc = f"pcurve ends {p.Distance(s0):.3e} {p.Distance(s1):.3e}"
                            except Exception as exn:
                                pc = f"pcurve ? {exn}"
                            print(f"      edge {str(c.GetType()).split('_')[-1]} chain {chain_of_edge.get(hash(e))} seg {seg_keys.get(hash(e))} "
                                  f"3d ends {d0:.3e} {d1:.3e} {pc} tol {BRep_Tool.Tolerance_s(e):.1e}")
                    else:
                        c = BRepAdaptor_Curve(s); where = f"edge {str(c.GetType()).split('_')[-1]} chain {chain_of_edge.get(hash(s))} seg {seg_keys.get(hash(s))}"
                    print(f"    [trace] {ri}: tol {x:.2e} (before {before.get(hash(s))}) {where}")

    def _bs_gap(self, ri, reg, n=16):
        """Largest distance from the region's boundary curves to its fitted B-spline surface."""
        from OCP.ShapeAnalysis import ShapeAnalysis_Surface
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        surf, _ = self._surface(reg)
        sas = ShapeAnalysis_Surface(surf)
        gap = 0.0
        for loop in self.loops.get(ri, []):
            for cid, _ in loop:
                if cid in self.poly_chains:
                    vs = self.chains[cid]["verts"]
                    pts = [self.V[a] + t * (self.V[b] - self.V[a]) for a, b in zip(vs[:-1], vs[1:])
                           for t in (0.25, 0.5, 0.75)]
                else:
                    e = self.edges.get(cid)
                    if e is None:
                        continue
                    c = BRepAdaptor_Curve(e)
                    pts = [c.Value(t) for t in np.linspace(c.FirstParameter(), c.LastParameter(), n)]
                    pts = [(p.X(), p.Y(), p.Z()) for p in pts]
                for p in pts:
                    sas.ValueOfUV(P(p), 1e-7)
                    gap = max(gap, sas.Gap())
        return gap

    @staticmethod
    def _max_tol(shape, before=None):
        """Largest vertex/edge tolerance of a shape, ignoring shared ones this face did not change."""
        from OCP.TopAbs import TopAbs_VERTEX, TopAbs_EDGE
        before = before or {}
        t = 0.0
        for kind, cast in ((TopAbs_VERTEX, TopoDS.Vertex_s), (TopAbs_EDGE, TopoDS.Edge_s)):
            ex = TopExp_Explorer(shape, kind)
            while ex.More():
                s = cast(ex.Current()); ex.Next()
                x = BRep_Tool.Tolerance_s(s)
                o = before.get(hash(s))
                if o is not None and x <= o * 1.0001:
                    continue
                t = max(t, x)
        return t

    def _true_area(self, reg):
        """Area the region's outline encloses on its own surface: the facets, finely subdivided and
        projected onto the surface (a coarse fillet's facets are noticeably smaller than the fillet)."""
        if reg.kind == "plane":
            return self._region_area(reg)
        if reg.kind == "bspline":
            return self._bspline_area(reg)
        T = self.V[self.F[reg.tris]]                         # (n, 3, 3)
        k = 4                                                # sub-triangles per edge
        out = 0.0
        pr = reg.prim
        bary = [(i / k, j / k) for i in range(k + 1) for j in range(k + 1 - i)]
        idx = {b: n for n, b in enumerate(bary)}
        tri = []
        for i in range(k):
            for j in range(k - i):
                tri.append((idx[(i / k, j / k)], idx[((i + 1) / k, j / k)], idx[(i / k, (j + 1) / k)]))
                if i + j < k - 1:
                    tri.append((idx[((i + 1) / k, j / k)], idx[((i + 1) / k, (j + 1) / k)], idx[(i / k, (j + 1) / k)]))
        Bc = np.array([(1 - u - v, u, v) for u, v in bary])            # (m, 3)
        tri = np.array(tri)
        for s in range(0, len(T), 2000):
            Ts = T[s:s + 2000]
            Q = np.einsum("mj,njk->nmk", Bc, Ts).reshape(-1, 3)
            for _ in range(2):
                d, nrm = pr.dist_normal(Q)
                Q = Q - d[:, None] * nrm
            Q = Q.reshape(len(Ts), len(Bc), 3)
            a, b, c = Q[:, tri[:, 0]], Q[:, tri[:, 1]], Q[:, tri[:, 2]]
            out += 0.5 * float(np.linalg.norm(np.cross(b - a, c - a), axis=2).sum())
        return out

    def _bspline_area(self, reg, k=3):
        """Area of a B-spline region on its own surface: its triangles mapped through the (u, v) of
        their corners, subdivided and evaluated on the surface."""
        pr = reg.prim
        uv, vids = getattr(pr, "uv", None), getattr(pr, "vids", None)
        if uv is None or vids is None:
            return self._region_area(reg)
        pos = np.searchsorted(vids, self.F[reg.tris])
        if np.any(pos >= len(vids)) or np.any(vids[np.minimum(pos, len(vids) - 1)] != self.F[reg.tris]):
            return self._region_area(reg)
        T = uv[pos]                                          # (n, 3, 2) corner (u, v)
        bary = [(i / k, j / k) for i in range(k + 1) for j in range(k + 1 - i)]
        idx = {b: n for n, b in enumerate(bary)}
        tri = []
        for i in range(k):
            for j in range(k - i):
                tri.append((idx[(i / k, j / k)], idx[((i + 1) / k, j / k)], idx[(i / k, (j + 1) / k)]))
                if i + j < k - 1:
                    tri.append((idx[((i + 1) / k, j / k)], idx[((i + 1) / k, (j + 1) / k)], idx[(i / k, (j + 1) / k)]))
        Bc = np.array([(1 - u - v, u, v) for u, v in bary])
        tri = np.array(tri)
        Q = np.einsum("mj,njk->nmk", Bc, T).reshape(-1, 2)
        X = pr.eval(Q).reshape(len(T), len(Bc), 3)
        a, b, c = X[:, tri[:, 0]], X[:, tri[:, 1]], X[:, tri[:, 2]]
        return 0.5 * float(np.linalg.norm(np.cross(b - a, c - a), axis=2).sum())

    def _face_problem(self, f, reg, ra):
        """None if the built face is a faithful version of the region, else what is wrong with it."""
        if f is None:
            return "none"
        fa = self._face_area(f)
        # boundary curves vs. their chords: allow a band along the outline plus a few percent
        if not (0.95 * ra - self._edge_slack(reg) < fa < 1.05 * ra + self._edge_slack(reg) + 1e-6):
            return f"area {fa:.3f} vs {ra:.3f}"
        if not self._inside_ok(f, reg):
            return "inside"
        if not self._geom_ok(f, reg):
            return "geom"
        return None

    def _edge_slack(self, reg):
        """Area of a thin band along the region's outline (curve-vs-chord differences live there)."""
        ri = self.regions.index(reg)
        per = 0.0
        sag = 0.0
        for loop in self.loops.get(ri, []):
            for cid, _ in loop:
                v = self.V[self.chains[cid]["verts"]]
                per += float(np.linalg.norm(np.diff(v, axis=0), axis=1).sum())
                for rj in self.chains[cid]["regions"]:
                    if rj >= 0:
                        sag = max(sag, self._sag(self.regions[rj]))
        return per * (2 * sag + 10 * self.ctol)

    def _is_sliver(self, ri, reg):
        """Narrower than the tolerance: no face to speak of (sewing closes the gap it leaves)."""
        per = 0.0
        for loop in self.loops.get(ri, []):
            for cid, _ in loop:
                v = self.V[self.chains[cid]["verts"]]
                per += float(np.linalg.norm(np.diff(v, axis=0), axis=1).sum())
        return per > 0 and 2 * self._region_area(reg) / per < 2 * self.ctol

    def _make_face_inner(self, ri, reg):
        # Closed periodic supports have no trim wire between regions. Build
        # their natural domain when the source region is itself a closed shell.
        # This is a topology case, not recognition by filename or dimensions.
        if reg.kind in ('sphere','torus') and not self.loops.get(ri):
            triangles=self.F[reg.tris]
            es=np.sort(np.concatenate([triangles[:,[0,1]],triangles[:,[1,2]],triangles[:,[2,0]]]),axis=1)
            _,uses=np.unique(es,axis=0,return_counts=True)
            if len(uses) and np.all(uses==2):
                surface,_=self._surface(reg)
                natural=BRepBuilderAPI_MakeFace(surface,self.ctol)
                if natural.IsDone():
                    face=natural.Face();problem=self._face_problem(face,reg,self._true_area(reg))
                    if problem is None and BRepCheck_Analyzer(face).IsValid():
                        self.report['natural_closed_support_faces']=self.report.get('natural_closed_support_faces',0)+1
                        return self._orient(face,reg),'ok'
        if self._is_sliver(ri, reg):
            return None, "sliver"
        surf, fr = self._surface(reg)
        ra = self._true_area(reg)
        why = []
        if fr is not None and not self._touches_poly(ri):
            try:
                f = self._rect_face(ri, reg, surf, fr)
            except Exception:
                f = None
            if f is not None:
                p = self._face_problem(f, reg, ra)
                if p is None and BRepCheck_Analyzer(f).IsValid():
                    self.report["rect_faces"] = self.report.get("rect_faces", 0) + 1
                    return self._orient(f, reg), "ok"
                why.append(f"rect:{p or 'invalid'}")
        if reg.kind == "plane":
            try:
                f = self._plane_face(ri, reg, surf)
            except Exception:
                f = None
            p = self._face_problem(f, reg, ra)
            if p is None:
                return self._orient(f, reg), "ok"
            why.append(f"plane:{p}")
        wires = self._wire_list(ri)
        if not wires:
            return None, " ".join(why + ["wire"])
        prec = max(self.ctol, 2 * reg.prim.err) if reg.kind == "bspline" else None
        f = self._wire_face(surf, wires, prec)
        p = self._face_problem(f, reg, ra)
        if p is not None:
            # the wires may describe the other side of the surface: flip them and retry
            f2 = self._wire_face(surf, [TopoDS.Wire_s(w.Reversed()) for w in wires], prec)
            p2 = self._face_problem(f2, reg, ra)
            if p2 is None:
                f = f2
            else:
                return None, " ".join(why + [f"wire:{p}", f"flip:{p2}"])
        return self._orient(f, reg), "ok"

    def _facet_faces(self, reg):
        """Fallback: one flat face per triangle, every edge shared, so the solid still closes."""
        out = []
        for t in reg.tris:
            a, b, c = (int(x) for x in self.F[t])
            es = [self._seg_edge(a, b), self._seg_edge(b, c), self._seg_edge(c, a)]
            if any(e is None for e in es):
                continue
            mw = BRepBuilderAPI_MakeWire()
            for e in es:
                mw.Add(e)
            if not mw.IsDone():
                continue
            # explicit plane from the mesh's own outward normal (needle triangles fool MakeFace)
            pa, pb, pc = self.V[a], self.V[b], self.V[c]
            n = np.cross(pb - pa, pc - pa)
            ed = [pb - pa, pc - pb, pa - pc]
            k = int(np.argmax([np.linalg.norm(x) for x in ed]))
            longest = float(np.linalg.norm(ed[k]))
            height = float(np.linalg.norm(n)) / max(longest, 1e-30)
            if height < 2 * self.ctol:
                continue        # thinner than the tolerance: the sewing closes it
            needle = height < 10 * self.ctol
            if needle:
                # its own normal is noise: take the surrounding facets' normal, square to the long edge
                vf = self.m.vertex_faces[[a, b, c]].ravel()
                vf = vf[vf >= 0]
                nn = (self.FN[vf] * self.AF[vf, None]).sum(0)
                dd = unit(ed[k])
                nn = nn - (nn @ dd) * dd
                if np.linalg.norm(nn) < 1e-12:
                    continue
                # keep the side the wire's own winding gives, or the face comes out inside-out
                n = unit(nn) if nn @ n >= 0 else -unit(nn)
            else:
                n = n / np.linalg.norm(n)
            xd = unit(ed[k])
            pln = gp_Pln(gp_Ax3(P((pa + pb + pc) / 3), D(n), D(xd)))
            mf = BRepBuilderAPI_MakeFace(pln, mw.Wire(), True)
            if not mf.IsDone():
                continue
            f = mf.Face()
            if needle and not BRepCheck_Analyzer(f).IsValid():
                sff = ShapeFix_Face(f); sff.SetPrecision(max(2 * height, self.ctol))
                sff.SetMaxTolerance(max(4 * height, 20 * self.ctol)); sff.Perform()
                f = sff.Face()
                if f.IsNull():
                    continue
                ne, ex = 0, TopExp_Explorer(f, TopAbs_EDGE)
                while ex.More():
                    ne += 1; ex.Next()
                if ne < 3:                       # the fix collapsed it: leave the sliver to sewing
                    continue
            out.append(f)
        return out

    # ---------------- main
    def build(self):
        emit = getattr(self, 'progress', lambda stage,message: None)
        emit('build_boundaries','Extracting shared boundary chains')
        diag = float(np.linalg.norm(self.m.bounds[1] - self.m.bounds[0]))
        self.ctol = max(self.tol, 1e-6 * diag)
        self.vtol = max(1e-5, 1e-6 * diag)
        if not hasattr(self, "sew_steps"):
            self.sew_steps = (10 * self.ctol, 40 * self.ctol)
        tri_region = np.full(len(self.F), -1)
        for i, r in enumerate(self.regions):
            tri_region[r.tris] = i
        self.chains, self.loops, self.corners = boundary_chains(self.F, tri_region, len(self.V))
        self.vtx, self.edges, self.edge_kind, self.seg_edges = {}, {}, {}, {}
        self.poly_chains = set()
        self._trim_polyline_requests = set()
        self._trim_support_for_chain = {}
        self._trim_support_edges = {}
        chains_of = defaultdict(set)
        for ri, loops in self.loops.items():
            for loop in loops:
                for cid, _ in loop:
                    chains_of[ri].add(cid)
        regions_of_chain = defaultdict(set)
        for ri, cs in chains_of.items():
            for cid in cs:
                regions_of_chain[cid].add(ri)
        built, failed, why_failed = {}, set(), {}
        facet_cache = {}

        def settle(todo):
            """Build faces for todo; failures turn their chains into shared polylines, neighbours rebuild."""
            for _round in range(8):
                for ri in todo:
                    if ri in failed:
                        continue
                    f, why = self._make_face(ri, self.regions[ri])
                    if f is None:
                        requested=self._trim_polyline_requests & chains_of[ri]
                        if not requested:
                            failed.add(ri); why_failed[ri] = why
                        built.pop(ri, None)
                    else:
                        built[ri] = f
                new_poly = ({cid for ri in failed for cid in chains_of[ri]}
                            | self._trim_polyline_requests) - self.poly_chains
                self._trim_polyline_requests.clear()
                if not new_poly:
                    return
                self._prepare_trim_support_edges(new_poly)
                self.poly_chains |= new_poly
                for cid in new_poly:
                    self.edges.pop(cid, None)
                todo = sorted({rj for cid in new_poly for rj in regions_of_chain[cid]} - failed)

        emit('build_edges',f'Constructing {len(self.chains)} shared boundary curves')
        for cid in range(len(self.chains)):          # decide every boundary curve (or polyline) up front
            self._edge(cid)
        emit('build_faces',f'Constructing {len(self.regions)} BRep faces')
        settle(list(range(len(self.regions))))
        # assemble; faces still owning open edges after sewing fall back to facets, and we go again
        for attempt in range(1 if os.environ.get("MESH2CAD_NOSEAM") else 10):
            self._repair_trim_parameters()
            emit('build_sew',f'Assembling and sewing BRep, pass {attempt+1}')
            faces, owners = [], []
            for ri, reg in enumerate(self.regions):
                if ri in failed:
                    if ri not in facet_cache:
                        facet_cache[ri] = self._facet_faces(reg)
                    fs = facet_cache[ri]
                else:
                    fs = [built[ri]]
                for f in fs:
                    # faces smaller than the sewing tolerance only confuse it; it closes their gap
                    if self._face_area(f) <= (2 * self.ctol) ** 2:
                        continue
                    faces.append(f); owners.append(ri)
            shape, todo = self._assemble(faces, owners)
            newly = set()
            for cands in todo:                   # preferred region first; skip ones already facets
                for r in cands:
                    if r not in failed:
                        newly.add(r); break
            self.report["seam_rounds"] = attempt
            if not newly and self.report.get("solid") is False:
                # nothing left to point at: the loosely-toleranced freeform faces are the usual
                # suspects - demote the loosest half of them and try again
                loose = sorted((r for r in self.relaxed_used if r not in failed),
                               key=lambda r: -self.relaxed_used[r])
                newly = set(loose[:max(1, (len(loose) + 1) // 2)]) if loose else set()
            if not newly:
                break
            if self.verbose:
                print(f"  seam round {attempt}: demoting {len(newly)} face(s) to facets")
            for r in newly:
                failed.add(r); why_failed[r] = "seam"; built.pop(r, None)
            settle([])
        for ri, reg in enumerate(self.regions):
            if ri in failed:
                self.report["faces_fallback"] += 1
                self.report["fallback_regions"].append({"region": ri, "kind": reg.kind, "why": why_failed[ri],
                                                        "tris": int(len(reg.tris))})
            else:
                self.report["faces_ok"] += 1
        self.report["polyline_chains"] = len(self.poly_chains)
        self.report["edges"] = dict(zip(*np.unique(list(self.edge_kind.values()), return_counts=True))) \
            if self.edge_kind else {}
        self.report["edges"] = {k: int(v) for k, v in self.report["edges"].items()}
        return shape

    @staticmethod
    def _free_edges(shape):
        from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
        from OCP.TopAbs import TopAbs_EDGE
        fb = ShapeAnalysis_FreeBounds(shape, 1e-3)
        n = 0
        for w in (fb.GetClosedWires(), fb.GetOpenWires()):
            ex = TopExp_Explorer(w, TopAbs_EDGE)
            while ex.More():
                n += 1; ex.Next()
        return n

    def _unify(self, solid):
        """Merge neighbouring faces on the same surface (e.g. flat fallback facets); keep only if still valid."""
        from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
        try:
            u = ShapeUpgrade_UnifySameDomain(solid, True, True, False)
            u.SetLinearTolerance(self.ctol)
            u.Build()
            res = u.Shape()
        except Exception:
            return solid
        if res.IsNull() or not BRepCheck_Analyzer(res).IsValid() or self._free_edges(res) != 0:
            return solid
        ex = TopExp_Explorer(res, TopAbs_FACE); nres = 0
        while ex.More():
            nres += 1; ex.Next()
        self.report["faces_after_merge"] = nres
        ex2 = TopExp_Explorer(res, TopAbs_SHELL)
        if not ex2.More():
            return solid
        from OCP.TopAbs import TopAbs_SOLID
        ex3 = TopExp_Explorer(res, TopAbs_SOLID)
        return TopoDS.Solid_s(ex3.Current()) if ex3.More() else solid

    def _owners_map(self, sew, shape, faces, owners):
        from OCP.TopTools import TopTools_IndexedMapOfShape
        from OCP.TopExp import TopExp
        fidx = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, TopAbs_FACE, fidx)
        reg_of = {}
        for f, ri in zip(faces, owners):
            g = sew.Modified(f) if sew.IsModified(f) else f
            k = fidx.FindIndex(g)
            if k:
                reg_of[k] = ri
        return fidx, reg_of

    def _open_owners(self, sew, shape, faces, owners):
        """Regions to demote for the open edges left after sewing.

        An open edge has a partner across the gap (usually an open edge of the neighbouring face);
        of the two faces only the smaller one is demoted, so a big face is not thrown away because
        of a tiny neighbour.  Edges without a partner demote their own face."""
        from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape
        from OCP.TopExp import TopExp
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from scipy.spatial import cKDTree
        fidx, reg_of = self._owners_map(sew, shape, faces, owners)
        emap = TopTools_IndexedDataMapOfShapeListOfShape()
        TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, emap)
        open_e = []                                   # (region, sample points)
        for i in range(1, emap.Extent() + 1):
            fl = list(emap.FindFromIndex(i))
            e = TopoDS.Edge_s(emap.FindKey(i))
            if len(fl) == 1 and not BRep_Tool.Degenerated_s(e):
                r = reg_of.get(fidx.FindIndex(fl[0]))
                if r is None:
                    continue
                c = BRepAdaptor_Curve(e)
                u0, u1 = c.FirstParameter(), c.LastParameter()
                pts = []
                for t in np.linspace(0.1, 0.9, 5):
                    p = c.Value(u0 + t * (u1 - u0)); pts.append((p.X(), p.Y(), p.Z()))
                open_e.append((r, np.array(pts)))
        if not open_e:
            return set()
        area = {r: self._region_area(self.regions[r]) for r, _ in open_e}
        P = np.vstack([p for _, p in open_e])
        lab = np.repeat(np.arange(len(open_e)), 5)
        tree = cKDTree(P)
        out = set()
        for k, (r, pts) in enumerate(open_e):
            # nearest sample of another region's open edge, for each of this edge's samples
            votes = defaultdict(int)
            for q in pts:
                for j in tree.query_ball_point(q, r=0.25):
                    rj = open_e[lab[j]][0]
                    if rj != r:
                        votes[rj] += 1
            if not votes:
                out.add((r,)); continue
            rj = max(votes, key=votes.get)
            out.add((r, rj) if area[r] <= area[rj] else (rj, r))
        return out

    def _bad_owners(self, sew, shape, faces, owners):
        """Regions whose (sewn) faces the validity checker objects to."""
        fidx, reg_of = self._owners_map(sew, shape, faces, owners)
        an = BRepCheck_Analyzer(shape)
        out = set()
        for k in range(1, fidx.Extent() + 1):
            res = an.Result(fidx.FindKey(k))
            if res is not None and any("NoError" not in str(x) for x in res.Status()):
                r = reg_of.get(k)
                if r is not None:
                    out.add((r,))
        return out

    def _roundtrip_ok(self, shape, bad=None):
        """Write the shape to STEP and read it back: is it valid closed solid(s)?  If `bad` (a set) is
        given, the regions under faces the checker rejects are added to it."""
        import tempfile
        from OCP.STEPControl import STEPControl_Reader
        from OCP.TopAbs import TopAbs_SOLID
        try:
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "check.step")
                if not write_step(shape, p):
                    return False
                r = STEPControl_Reader()
                if int(r.ReadFile(p)) != 1:
                    return False
                r.TransferRoots()
                s = r.OneShape()
                an = BRepCheck_Analyzer(s)
                ok = an.IsValid() and self._free_edges(s) == 0 and TopExp_Explorer(s, TopAbs_SOLID).More()
                if not ok and bad is not None:
                    bad |= self._bad_regions_by_place(s, an)
                cache = getattr(self, '_roundtrip_cache_path', None)
                if ok and cache is not None:
                    import shutil
                    shutil.copyfile(p, cache)
                    self._roundtrip_cache_shape = shape
                return bool(ok)
        except Exception:
            return False

    def _bad_regions_by_place(self, s, an):
        """Regions under the faces a checker rejects, found by where the faces are."""
        from scipy.spatial import cKDTree
        if getattr(self, "_tc_tree", None) is None:
            self._tc_tree = cKDTree(self.TC)
            self._tri_region = np.full(len(self.F), -1)
            for i, r in enumerate(self.regions):
                self._tri_region[r.tris] = i
        out = set()
        ex = TopExp_Explorer(s, TopAbs_FACE)
        while ex.More():
            f = ex.Current(); ex.Next()
            res = an.Result(f)
            if res is None or all("NoError" in str(x) for x in res.Status()):
                continue
            g = GProp_GProps(); BRepGProp.SurfaceProperties_s(f, g)
            c = g.CentreOfMass()
            _, t = self._tc_tree.query([c.X(), c.Y(), c.Z()])
            r = int(self._tri_region[t])
            if r >= 0:
                out.add((r,))
        return out

    def _sew(self, faces, tol):
        sew = BRepBuilderAPI_Sewing(tol)
        for f in faces:
            sew.Add(f)
        sew.Perform()
        shape = sew.SewedShape()
        return sew, shape, self._free_edges(shape)

    def _assemble(self, faces, owners=None):
        """Sew the faces into solids.  Returns (shape, regions to demote to facets before trying again).

        Faces share their edges, so sewing only has to close fit-sized gaps.  A tight sewing is tried
        first, then a somewhat looser one; a result is accepted only if it closes into valid solids.
        Otherwise the faces with open edges (or that the checker rejects) are reported back, so the
        caller can replace them by facets - a wide sewing tolerance would mangle small features."""
        from OCP.ShapeFix import ShapeFix_ShapeTolerance
        from OCP.TopoDS import TopoDS_Compound
        comp = TopoDS_Compound(); self.B.MakeCompound(comp)
        for f in faces:
            self.B.Add(comp, f)
        diag = float(np.linalg.norm(self.m.bounds[1] - self.m.bounds[0]))
        cap = max(0.02, 2e-4 * diag)
        ShapeFix_ShapeTolerance().LimitTolerance(comp, 1e-7, cap)
        tols = sorted({min(t, cap) for t in self.sew_steps})
        first, todo = None, set()
        for tol in tols:
            sew, shape, free = self._sew(faces, tol)
            if first is None:
                first = (sew, shape, free, tol)
            if self.verbose:
                print(f"  sewing at {tol:.1e}: {free} open edges")
            if free == 0:
                # (a near-closed shell can still come out right: the shell fixer and the STEP
                # round trip have the last word)
                result, ok = self._solidify(shape, 0, owners, diag)
                if self.report.get("shells"):
                    # the in-memory check and a STEP reader don't always agree (flags recomputed on
                    # reading, shells the reader won't make solids of): the file is what matters
                    bad = set()
                    ok = self._roundtrip_ok(result, bad)
                    todo |= bad
                    self.report["solid"] = ok
                if self.verbose:
                    print(f"    closed; valid={ok}")
                if ok:
                    self.report.update(sew_tol=tol, free_edges=0)
                    return result, set()
                if owners is not None:
                    try:
                        todo |= self._bad_owners(sew, result, faces, owners)
                    except Exception as ex:
                        if self.verbose:
                            print("  could not map bad faces to regions:", ex)
                closed = (result, tol)
        sew, shape, free, tol = first
        if owners is not None and free:
            try:
                todo |= self._open_owners(sew, shape, faces, owners)
            except Exception as ex:
                if self.verbose:
                    print("  could not map open edges to regions:", ex)
        if free and "closed" in locals():
            # closed (with a few bad faces) beats open: hand that one back if nothing else works out
            result, tol = closed
            self.report.update(sew_tol=tol, free_edges=0)
            return result, todo
        self.report.update(sew_tol=tol, free_edges=free)
        result, ok = self._solidify(shape, free, owners, diag)
        return result, todo

    def _solidify(self, shape, free, owners, diag):
        """Shells -> solids (a compound when there are several bodies).  Returns (shape, valid closed?)."""
        ex = TopExp_Explorer(shape, TopAbs_SHELL)
        shells = []
        while ex.More():
            sh = TopoDS.Shell_s(ex.Current()); ex.Next()
            g = GProp_GProps(); BRepGProp.SurfaceProperties_s(sh, g)
            if abs(g.Mass()) > 1e-6 * diag * diag:          # drop zero-area scraps sewing leaves behind
                shells.append(sh)
        # Sewing may return a single naturally closed face directly, without
        # an explicit shell container. Wrap only zero-free-boundary faces;
        # ordinary open faces cannot be promoted to a solid this way.
        if not shells and self.report.get('natural_closed_support_faces'):
            from OCP.TopoDS import TopoDS_Shell
            faces=TopExp_Explorer(shape,TopAbs_FACE)
            while faces.More():
                face=TopoDS.Face_s(faces.Current());faces.Next()
                if self._free_edges(face)==0:
                    shell=TopoDS_Shell();self.B.MakeShell(shell);self.B.Add(shell,face);shell.Closed(True);shells.append(shell)
        self.report["shells"] = len(shells)
        if not shells:
            self.report["solid"] = False
            return shape, False
        solids = []
        for sh in shells:
            sfs = ShapeFix_Shell(sh); sfs.Perform()
            ms = BRepBuilderAPI_MakeSolid(sfs.Shell())
            if not ms.IsDone():
                self.report["solid"] = False
                return shape, False
            sol = ShapeFix_Solid(ms.Solid()); sol.Perform()
            solid = sol.Solid()
            if solid.IsNull():
                solid = ms.Solid()
            g = GProp_GProps(); BRepGProp.VolumeProperties_s(solid, g)
            if g.Mass() < 0:
                solid = solid.Reversed()
            solids.append(solid)
        multi_facets = owners is not None and len(set(owners)) < len(owners)
        if free == 0 and multi_facets:
            solids = [self._unify(s) for s in solids]
        if len(solids) == 1:
            result = solids[0]
        else:                                                # several separate bodies (e.g. print-in-place)
            result = TopoDS_Compound(); self.B.MakeCompound(result)
            for s in solids:
                self.B.Add(result, s)
        self.report["bodies"] = len(solids)
        ok = bool(free == 0 and BRepCheck_Analyzer(result).IsValid())
        self.report["solid"] = ok
        return result, ok


def write_step(shape, path, tolerance=None):
    """Write AP214 STEP; OpenCascade's chatter on stdout is swallowed."""
    import os, sys
    Interface_Static.SetCVal_s("write.step.schema", "AP214")
    sys.stdout.flush()
    saved = os.dup(1)
    w = None
    try:
        with open(os.devnull, "w") as nul:
            os.dup2(nul.fileno(), 1)
            w = STEPControl_Writer()
            if tolerance is not None:
                if not math.isfinite(tolerance) or tolerance<=0:raise ValueError('STEP uncertainty must be finite and positive')
                w.SetTolerance(float(tolerance))
            w.Transfer(shape, STEPControl_AsIs)
            ok = w.Write(str(path))
    finally:
        if w is not None and tolerance is not None:w.UnsetTolerance()
        os.dup2(saved, 1); os.close(saved)
    return int(ok) == 1
