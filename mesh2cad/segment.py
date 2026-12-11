"""Split a CAD-exported triangle mesh into regions, one per original face.

1. Flat patches: maximal connected sets of coplanar triangles.  On a CAD
   export, a planar face is one patch; a cylinder is a ring of strip patches;
   a sphere/torus is mostly single-triangle patches.
2. Curved regions: seeded from small patches with gently-bending neighbours,
   fitted (cylinder / cone / sphere / torus) and grown across neighbouring
   patches whose vertices lie on the surface and whose facets look like
   genuine facets of it (normal agrees, bulge and turn per facet plausible).
   Pass 1 is permissive and only used to learn how finely this file was
   tessellated (from its cylinders); pass 2 uses those learned limits.
3. Everything left is planar.  Same-surface neighbours are merged.

Limits are expressed relative to the cylinders' facet bend and bulge, using
ratios measured on CAD exports (spheres/cones/tori bend ~1.9x and bulge ~3x
more per facet than cylinders on the same export).
"""
from __future__ import annotations
import math
from time import monotonic
from collections import deque, defaultdict
import numpy as np
import trimesh
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from .fit import (unit, fit_plane, fit_sphere, fit_revolution, revolution_axes, refit, SIMPLICITY)

KINDS = ("cylinder", "cone", "sphere", "torus")


class Region:
    def __init__(self, kind, prim, patches, sign=1.0):
        self.kind, self.prim, self.patches, self.sign = kind, prim, set(patches), sign
        self.tris = None

    def __repr__(self):
        return f"Region({self.prim}, {len(self.patches)} patches)"


class Segmenter:
    def __init__(self, mesh: trimesh.Trimesh, tol=None, a_flat=0.5, a_smooth=50.0, a_norm=1.5,
                 verbose=False,canonical_planar_corners=False):
        self.canonical_planar_corners=canonical_planar_corners
        self.m = mesh
        # plain arrays: trimesh re-hashes its cached properties on every access
        self.V = np.array(mesh.vertices)
        self.F = np.array(mesh.faces)
        self.TC = np.array(mesh.triangles_center)
        self.diag = float(np.linalg.norm(mesh.bounds[1] - mesh.bounds[0]))
        self.a_flat = math.radians(a_flat)
        self.a_smooth = math.radians(a_smooth)
        self.cos_norm = math.cos(math.radians(a_norm))
        self.verbose = verbose
        self.sag_loose = max(0.25, 0.02 * self.diag)
        self.user_tol = tol
        if tol:
            self.tol = tol
            self._build_patches()
            self.noise = None
        else:
            # start tight (exact CAD exports) and loosen only while flat faces look noisier than the tolerance
            self.noise = None
            for f in (2e-6, 1e-5, 5e-5, 1e-4):
                self.tol = f * self.diag
                self._build_patches()
                self.noise = self._estimate_noise()
                if self.noise < 0.3 * self.tol:
                    break
            new = float(np.clip(10 * self.noise, 2e-6 * self.diag, 1e-4 * self.diag))
            if abs(new - self.tol) > 0.25 * self.tol:
                self.tol = new
                self._build_patches()
        self._build_patch_graph()
        self._loose_limits()

    # ------------------------------------------------------------ patches
    def _build_patches(self):
        m, V = self.m, self.V
        adj = m.face_adjacency
        ang = m.face_adjacency_angles
        uns = m.face_adjacency_unshared
        n = m.face_normals
        F = m.faces
        d1 = np.abs(((V[uns[:, 1]] - V[F[adj[:, 0], 0]]) * n[adj[:, 0]]).sum(1))
        d0 = np.abs(((V[uns[:, 0]] - V[F[adj[:, 1], 0]]) * n[adj[:, 1]]).sum(1))
        ok = (ang < self.a_flat) & (d0 < self.tol) & (d1 < self.tol)
        nf = len(F)
        g = coo_matrix((np.ones(ok.sum()), (adj[ok, 0], adj[ok, 1])), shape=(nf, nf))
        ncomp, lab = connected_components(g, directed=False)
        self.patch_of_tri = lab
        order = np.argsort(lab, kind="stable")
        bounds = np.searchsorted(lab[order], np.arange(ncomp + 1))
        self.ptris = [order[bounds[i]:bounds[i + 1]] for i in range(ncomp)]
        area = m.area_faces
        self.parea = np.array([area[t].sum() for t in self.ptris])
        self.pnormal = np.array([unit((n[t] * area[t, None]).sum(0)) for t in self.ptris])
        tc = m.triangles_center
        self.pcent = np.array([(tc[t] * area[t, None]).sum(0) / max(area[t].sum(), 1e-30) for t in self.ptris])
        self.pverts = [np.unique(F[t]) for t in self.ptris]
        if self.canonical_planar_corners:
            # Subdivision adds no geometry inside a planar patch. Fit curved
            # hypotheses to its convex corners, not tessellation-density weights.
            from scipy.spatial import ConvexHull,QhullError
            for p,ids in enumerate(self.pverts):
                if len(ids)<=3:continue
                points=V[ids];center=points.mean(0);_,singular,axes=np.linalg.svd(points-center,full_matrices=False)
                if singular[-1]>max(self.tol,1e-9)*len(points)**.5:continue
                try:
                    xy=(points-center)@axes[:2].T;corners=list(ConvexHull(xy).vertices);changed=True
                    while changed and len(corners)>3:
                        changed=False
                        for j in range(len(corners)):
                            a,b,c=xy[corners[j-1]],xy[corners[j]],xy[corners[(j+1)%len(corners)]];edge=c-a;distance=abs(edge[0]*(b-a)[1]-edge[1]*(b-a)[0])/max(np.linalg.norm(edge),1e-15)
                            if distance<=2*self.tol:corners.pop(j);changed=True;break
                    self.pverts[p]=ids[corners]
                except QhullError:pass

        self.np = ncomp
        # needle triangles: corners nearly in a line, so their facet normal says little
        tri = V[F]
        e = np.linalg.norm(tri - np.roll(tri, -1, axis=1), axis=2)
        alt_min = 2 * area / np.maximum(e.max(1), 1e-30)
        needle = alt_min < 0.08 * e.max(1)
        self.pneedle = np.array([len(t) == 1 and bool(needle[t[0]]) for t in self.ptris])

    def _estimate_noise(self):
        """Coordinate noise of the file, from the residuals of its biggest flat patches."""
        big = np.argsort(-self.parea)[:30]
        res = []
        for p in big:
            if len(self.pverts[p]) >= 4:
                P = self.V[self.pverts[p]]
                res.append(np.abs(fit_plane(P).dist(P)).max())
        # a high percentile, not the maximum: one gently curved face swallowed into a 'flat' patch
        # must not make the whole file look noisy
        return float(np.percentile(res, 75)) if res else 1e-6 * self.diag

    def _build_patch_graph(self):
        m = self.m
        adj = m.face_adjacency
        pa, pb = self.patch_of_tri[adj[:, 0]], self.patch_of_tri[adj[:, 1]]
        diff = pa != pb
        elen = np.linalg.norm(self.V[m.face_adjacency_edges[:, 0]] - self.V[m.face_adjacency_edges[:, 1]], axis=1)
        self.padj = [dict() for _ in range(self.np)]
        for a, b, L in zip(pa[diff], pb[diff], elen[diff]):
            if b in self.padj[a]:
                self.padj[a][b][1] += L
            else:
                c = float(np.clip(self.pnormal[a] @ self.pnormal[b], -1, 1))
                self.padj[a][b] = [math.acos(c), L]
                self.padj[b][a] = self.padj[a][b]

    # ------------------------------------------------------------ limits
    def _loose_limits(self):
        self.a_bend = min(self.a_smooth, math.radians(35))   # CAD exports rarely bend more per facet
        self.max_spread = 1.5 * self.a_smooth
        self.max_sag = self.sag_loose
        self.step_lim = {"cylinder": self.a_smooth, "cone": self.a_smooth, "sphere": np.inf, "torus": np.inf}
        self.est_step = self.est_sag = None

    def _learned_limits(self, est_step, est_sag):
        self.est_step, self.est_sag = est_step, est_sag
        # sphere/torus pole fans bend more than cylinder strips: generous, but keeps chamfers out
        self.a_bend = min(self.a_smooth, max(3.5 * est_step, math.radians(20)))
        self.max_spread = max(2.5 * est_step, math.radians(3))
        # bulge grows with radius, so it is not learned: the per-facet turn limit covers it
        self.max_sag = self.sag_loose
        self.step_lim = {"cylinder": max(2.0 * est_step, math.radians(2)),
                         "cone": max(3.0 * est_step, math.radians(3)),
                         "sphere": np.inf, "torus": np.inf}

    # ------------------------------------------------------------ tests
    def _fits(self, prim, sign, p, tol=None, cos_norm=None):
        tol = tol or self.tol
        cos_norm = cos_norm or self.cos_norm
        P = self.V[self.pverts[p]]
        d, Nv = prim.dist_normal(P)
        if np.abs(d).max() > tol:
            return False
        # how much the surface turns across this patch: a real facet can't span much more
        # than the exporter's own facet-to-facet step
        spread = math.acos(min(1.0, max(-1.0, float((Nv @ Nv.T).min()))))
        # doubly curved surfaces turn in two directions across a facet: its diagonal turns ~sqrt(2) more
        if spread > self.max_spread * (1.5 if prim.kind in ("sphere", "torus") else 1.0):
            return False
        sn = unit(Nv.mean(0) * sign)
        c = float(sn @ self.pnormal[p])
        if c < cos_norm and not self.pneedle[p]:
            # a flat facet can only follow the surface as closely as the surface turns across it
            allow = math.acos(min(1.0, cos_norm)) + 0.55 * spread
            if c < math.cos(allow):
                return False
        if np.abs(prim.dist(self.TC[self.ptris[p]])).max() > self.max_sag:
            return False
        return True

    def _sane(self, prim, P):
        """Reject degenerate fits (planes passed off as huge cylinders etc.)."""
        big = 5 * self.diag
        if prim.kind == "cylinder" and prim.R > big:
            return False
        if prim.kind == "sphere" and prim.r > big:
            return False
        if prim.kind == "torus" and (prim.R > big or prim.r > big):
            return False
        if prim.kind == "cone":
            if np.linalg.norm(prim.apex - P.mean(0)) > 20 * self.diag or prim.alpha < math.radians(0.5):
                return False
        pl = fit_plane(P)
        if np.abs(pl.dist(P)).max() < self.tol:      # it is flat: let it be a plane
            return False
        return True

    def _region_stats(self, prim, region):
        """Largest facet-to-facet bend, largest and mean chord bulge inside a region."""
        step = 0.0
        for p in region:
            for nb, (ang, _) in self.padj[p].items():
                if nb in region:
                    step = max(step, ang)
        tris = np.concatenate([self.ptris[p] for p in region])
        F = self.F[tris]
        mids = 0.5 * (self.V[F] + self.V[np.roll(F, -1, axis=1)]).reshape(-1, 3)
        d = np.abs(prim.dist(np.vstack([mids, self.TC[tris]])))
        return step, float(d.max()), float(d.mean())

    MIN_VERTS = {"cylinder": 8, "sphere": 7, "cone": 9, "torus": 11}

    def _plausible(self, prim, region, min_patches):
        if len(region) < min_patches:
            return None
        nv = len(np.unique(np.concatenate([self.pverts[p] for p in region])))
        if nv < self.MIN_VERTS[prim.kind]:          # enough points to actually pin the surface down
            return None
        step, sag, dev = self._region_stats(prim, region)
        if step > self.step_lim[prim.kind] or sag > self.max_sag:
            return None
        return step, sag, dev

    # ------------------------------------------------------------ seeds & growth
    def _smooth_nbs(self, p, free):
        return [(nb, ang, L) for nb, (ang, L) in self.padj[p].items()
                if free[nb] and self.a_flat * 0.5 < ang <= self.a_bend]

    def _seed_groups(self, s, free):
        """Candidate starting groups around seed patch s: similar-sized smooth neighbours only."""
        hi, lo = 8 * self.parea[s], self.parea[s] / 8
        groups = []
        # 1) chain across the longest shared edges (rings of cylinder strips, rows of torus quads)
        chain = [s]
        nbs = sorted(self._smooth_nbs(s, free), key=lambda t: -t[2])
        for start in nbs[:2]:
            cur = start[0]
            for _ in range(3):
                if cur in chain or not (lo <= self.parea[cur] <= hi):
                    break
                chain.append(cur)
                nxt = [t for t in sorted(self._smooth_nbs(cur, free), key=lambda t: -t[2]) if t[0] not in chain]
                if not nxt:
                    break
                cur = nxt[0][0]
        groups.append(chain)
        # 2) one ring and 3) two rings of smooth neighbours
        for depth in (1, 2):
            grp, q, seen = [s], deque([(s, 0)]), {s}
            while q and len(grp) < 30:
                p, d = q.popleft()
                if d >= depth:
                    continue
                for nb, ang, L in self._smooth_nbs(p, free):
                    if nb in seen:
                        continue
                    seen.add(nb)
                    if not (lo <= self.parea[nb] <= hi):
                        continue
                    grp.append(nb); q.append((nb, d + 1))
            groups.append(grp)
        out, seen_sets = [], []
        for g in groups:
            fs = frozenset(g)
            if len(g) >= 3 and fs not in seen_sets:
                seen_sets.append(fs); out.append(g)
        return out

    def _grow(self, prim, sign, init, free, matches=None):
        region = set(init)
        q = deque(init)
        while q:
            p = q.popleft()
            for nb, (ang, _) in self.padj[p].items():
                if nb in region or not free[nb] or ang > self.a_bend:
                    continue
                if (matches(nb) if matches is not None else self._fits(prim, sign, nb)):
                    region.add(nb); q.append(nb)
        return region

    def _region_points(self, patches):
        vs = np.unique(np.concatenate([self.pverts[p] for p in patches]))
        return self.V[vs]

    def _orientation(self, prim, patches):
        pl = list(patches)
        return float(np.sign((prim.normal(self.pcent[pl]) * self.pnormal[pl]).sum(1) @ self.parea[pl]) or 1.0)

    def _try_kind(self, kind, grp, free, context=None):
        # Refinement repeatedly revisits the same unchanged primitive/patch.
        # This cache lives for one candidate only, so limits, patch geometry and
        # free-region state cannot change underneath a saved pointwise test.
        fit_cache={}
        def fits(primitive,orientation,patch):
            key=(primitive,orientation,patch)
            if key not in fit_cache:
                fit_cache[key]=self._fits(primitive,orientation,patch)
            return fit_cache[key]
        if context is None:context={}
        if 'geometry' not in context:
            P=context["points"] if "points" in context else self._region_points(grp)
            C,N,W=self.pcent[grp],self.pnormal[grp],self.parea[grp]
            ext=float(np.linalg.norm(P.max(0)-P.min(0)))
            context['geometry']=(P,C,N,W,ext)
        P,C,N,W,ext=context['geometry']
        if kind == "sphere":
            prim = fit_sphere(P)
        else:
            if 'axes' not in context:
                context['axes']=revolution_axes(C,N,W,extra_axes=self.known_axes,extra_dirs=self.main_dirs)
            prim = fit_revolution(kind, P, C, N, W, screen=max(50 * self.tol, 0.05 * ext),
                                  extra_axes=self.known_axes, extra_dirs=self.main_dirs, exact=0.3 * self.tol,
                                  good=0.5 * self.tol,prepared_axes=context['axes'])
        if prim is None or not self._sane(prim, P):
            return None
        sign = self._orientation(prim, grp)
        if not all(fits(prim, sign, p) for p in grp):
            return None
        region = set(grp)
        for _ in range(4):
            grown = self._grow(prim, sign, list(region), free,matches=lambda p:fits(prim,sign,p))
            new = refit(prim, self._region_points(grown))
            if new is None:
                break
            nsign = self._orientation(new, grown)
            keep = {p for p in grown if fits(new, nsign, p)}
            keep = self._connected(keep, grp[0]) if grp[0] in keep else set()
            if len(keep) < len(grp):
                break
            prim, sign = new, nsign
            if keep == region:
                break
            region = keep
        if not region or not all(fits(prim, sign, p) for p in region):
            return None
        if not self._sane(prim, self._region_points(region)):
            return None
        return prim, sign, region

    def _connected(self, S, start):
        out, q = {start}, deque([start])
        while q:
            p = q.popleft()
            for nb in self.padj[p]:
                if nb in S and nb not in out:
                    out.add(nb); q.append(nb)
        return out

    # ------------------------------------------------------------ passes
    def _curved_pass(self, min_patches, free, regions_out, skip=None, failed=None, progress=None):
        nsmooth = np.array([sum(1 for (a, _) in self.padj[p].values() if self.a_flat * 0.5 < a <= self.a_bend)
                            for p in range(self.np)])
        seeds = [p for p in np.lexsort((self.parea, -nsmooth))
                 if nsmooth[p] > 0 and free[p] and (skip is None or not skip[p])]
        next_update = 0.
        for index, s in enumerate(seeds):
            if progress is not None and monotonic() >= next_update:
                progress(index, len(seeds))
                next_update = monotonic() + 5.
            if not free[s] or (skip is not None and skip[s]):
                continue
            best = None
            small = False         # found a fit, just smaller than this pass wants: not a dead seed
            for grp in self._seed_groups(s, free):
                if best is not None and set(grp) <= best[2]:
                    continue      # already inside the best region found from this seed: same answer
                Pg = self._region_points(grp)
                if np.abs(fit_plane(Pg).dist(Pg)).max() < self.tol:
                    continue      # flat group: nothing curved to find here
                ruled_ok = False
                context={"points": Pg}
                for kind in KINDS:
                    if ruled_ok and kind in ("cone", "torus"):
                        continue          # a cylinder fit exactly: cone/torus would only be its limit
                    r = self._try_kind(kind, grp, free,context)
                    if r is None:
                        continue
                    prim, sign, reg = r
                    st = self._plausible(prim, reg, min_patches)
                    if st is None:
                        if len(reg) < min_patches and self._plausible(prim, reg, 3) is not None:
                            small = True
                        continue
                    if kind == "cylinder":
                        ruled_ok = True
                    step, sag, dev = st
                    area = self.parea[list(reg)].sum()
                    # bigger wins; on a tie the surface that explains the flat facets best
                    # (smaller chord deviation), then the simpler type
                    if best is None or area > best[3] * 1.02:
                        better = True
                    elif area > best[3] * 0.98:
                        better = dev < best[6] * 0.9 or (dev < best[6] * 1.1 and
                                                         SIMPLICITY[kind] < SIMPLICITY[best[0].kind])
                    else:
                        better = False
                    if better:
                        best = (prim, sign, reg, area, step, sag, dev)
            if best is None:
                if failed is not None and not small:
                    failed[s] = True
                continue
            prim, sign, reg, _, step, sag, _ = best
            self._note_axis(prim)
            for p in reg:
                free[p] = False
            regions_out.append((Region(prim.kind, prim, reg, sign), step, sag))
            if self.verbose:
                print(f"  curved: {prim} {len(reg)} patches step={math.degrees(step):.1f} sag={sag:.4f}")

        if progress is not None:
            progress(len(seeds), len(seeds))

    def _tighten_tol(self, first):
        """Exact CAD exports put vertices on the true surface to ~1e-6: learn that from the cylinders
        found in pass 1, so loose local fits on freeform blends no longer pass in pass 2."""
        res = []
        for r, _, _ in first:
            if r.kind == "cylinder" and len(r.patches) >= 8:
                P = self._region_points(r.patches)
                res.append(float(np.percentile(np.abs(r.prim.dist(P)), 99)))
        if len(res) < 2:
            return
        noise = float(np.median(res))
        floor = max(4 * 6e-8 * float(np.abs(self.V).max()), 1e-7 * self.diag)
        new = max(8 * noise, floor)
        if new < 0.7 * self.tol:
            self.curved_noise = noise
            self.tol = new

    def _note_axis(self, prim):
        """Remember axes of found surfaces of revolution: later features are often coaxial."""
        if prim.kind not in ("cylinder", "cone", "torus"):
            return
        for o, a in self.known_axes:
            if abs(a @ prim.a) > 1 - 1e-8 and np.linalg.norm(np.cross(prim.o - o, a)) < self.tol:
                return
        self.known_axes.append((prim.o.copy(), prim.a.copy()))

    def _main_dirs(self, k=8):
        dirs = []
        for p in np.argsort(-self.parea):
            n = self.pnormal[p]
            if all(abs(n @ d) < 1 - 1e-6 for d in dirs):
                dirs.append(n)
            if len(dirs) >= k:
                break
        return dirs

    def run(self):
        emit = getattr(self, 'progress', lambda stage,message: None)
        emit('segment_axes', 'Finding dominant mesh directions')
        self.known_axes = []
        self.main_dirs = self._main_dirs()
        # pass 1 (permissive): learn this export's facet bend and bulge from its cylinders
        free = np.ones(self.np, bool)
        first = []
        failed1 = np.zeros(self.np, bool)
        emit('segment_pass1', 'Learning curved surfaces from source patches')
        self._curved_pass(6, free, first, failed=failed1,
                          progress=lambda count, total: emit('segment_pass1',
                              f'Learning curved surfaces: {count:,} of {total:,} search sites reviewed'))
        conf = defaultdict(list)
        for r, st, sg in first:
            a = self.parea[list(r.patches)]
            if len(a) >= 6 and a.max() <= 0.3 * a.sum():
                conf[r.kind].append((st, sg))
        # ratios measured on CAD exports: cone/sphere/torus bend ~1.9x, bulge ~3x a cylinder's
        learned = None
        if conf["cylinder"]:
            learned = (max(s for s, _ in conf["cylinder"]), max(g for _, g in conf["cylinder"]))
        elif conf["cone"]:
            learned = (max(s for s, _ in conf["cone"]) / 1.9, max(g for _, g in conf["cone"]) / 3)
        elif conf["torus"]:
            learned = (max(s for s, _ in conf["torus"]) / 1.9, max(g for _, g in conf["torus"]) / 1.2)
        if learned:
            self._learned_limits(*learned)
        if self.user_tol is None:
            self._tighten_tol(first)
        if self.verbose:
            print(f"  tol={self.tol:.2e} learned step={math.degrees(self.est_step or 0):.1f}deg "
                  f"sag={self.est_sag} -> spread<={math.degrees(self.max_spread):.1f} sag<={self.max_sag:.4f}")
        # pass 2: keep pass-1 regions that satisfy the learned limits, then fill the rest
        free = np.ones(self.np, bool)
        kept = []
        if learned:
            for r, _, _ in first:
                if all(self._fits(r.prim, r.sign, p) for p in r.patches) and \
                        self._plausible(r.prim, r.patches, 3) is not None:
                    kept.append((r, 0, 0))
                    for p in r.patches:
                        free[p] = False
        else:
            kept = list(first)
            for r, _, _ in first:
                for p in r.patches:
                    free[p] = False
        # seeds that found nothing in pass 1 and whose surroundings were untouched stay skipped
        touched = np.zeros(self.np, bool)
        for r, _, _ in first:
            for p in r.patches:
                touched[p] = True
                for nb in self.padj[p]:
                    touched[nb] = True
        emit('segment_pass2', 'Fitting remaining curved surface patches')
        self._curved_pass(3, free, kept, skip=failed1 & ~touched,
                          progress=lambda count, total: emit('segment_pass2',
                              f'Fitting remaining patches: {count:,} of {total:,} search sites reviewed'))
        regions = [r for r, _, _ in kept]
        for p in range(self.np):
            if free[p]:
                pr = fit_plane(self.V[self.pverts[p]])
                regions.append(Region("plane", pr, [p], float(np.sign(pr.n @ self.pnormal[p]) or 1.0)))
        emit('segment_cleanup', f'Merging and checking {len(regions)} surface regions')
        regions = self._merge_same(regions)
        regions = self._absorb_small(regions)
        regions = self._reject_untangent(regions)
        regions = self._absorb_slivers(regions)
        for r in regions:
            r.tris = np.concatenate([self.ptris[p] for p in r.patches])
        self.regions = regions
        return regions

    # ------------------------------------------------------------ cleanup
    def _region_of_patch(self, regions):
        rop = np.full(self.np, -1)
        for i, r in enumerate(regions):
            for p in r.patches:
                rop[p] = i
        return rop

    def _merge_same(self, regions):
        """Merge adjacent regions that sit on the same surface."""
        while True:
            rop = self._region_of_patch(regions)
            parent = list(range(len(regions)))
            planar_patches = {i: r.patches for i, r in enumerate(regions) if r.kind == "plane"}

            def find(i):
                while parent[i] != i:
                    parent[i] = parent[parent[i]]; i = parent[i]
                return i
            for i, r in enumerate(regions):
                for p in r.patches:
                    for nb in self.padj[p]:
                        j = rop[nb]
                        if j <= i or find(i) == find(j):
                            continue
                        rj = regions[j]
                        if rj.kind != r.kind:
                            continue
                        if r.kind == "plane":
                            # SVD plane normals have arbitrary signs. Compare outward
                            # normals, and fit the complete proposed group instead of
                            # extrapolating a skinny triangle's ill-conditioned plane.
                            # Keep both the existing angular and distance budgets.
                            if (r.sign * rj.sign * float(r.prim.n @ rj.prim.n)
                                    < math.cos(self.a_flat)):
                                continue
                            left, right = find(i), find(j)
                            patches = planar_patches[left] | planar_patches[right]
                            points = self._region_points(patches)
                            plane = fit_plane(points)
                            if np.abs(plane.dist(points)).max() < self.tol:
                                parent[right] = left
                                planar_patches[left] = patches
                                del planar_patches[right]
                            continue
                        if rj.sign * r.sign < 0:
                            continue
                        if np.abs(r.prim.dist(self._region_points(rj.patches))).max() < self.tol and \
                                np.abs(rj.prim.dist(self._region_points(r.patches))).max() < self.tol:
                            parent[find(j)] = find(i)
            groups = defaultdict(list)
            for i in range(len(regions)):
                groups[find(i)].append(i)
            if len(groups) == len(regions):
                return regions
            new = []
            for root, idx in groups.items():
                if len(idx) == 1:
                    new.append(regions[idx[0]]); continue
                pats = set().union(*[regions[i].patches for i in idx])
                prim = refit(regions[root].prim, self._region_points(pats))
                new.append(Region(regions[root].kind, prim, pats, self._orientation(prim, pats)))
            regions = new

    def _reject_untangent(self, regions):
        """A few strips that happen to lie on a cylinder may just be flat faces (a chamfer, a flat, a
        chamfer: any symmetric trapezoid profile is concyclic).  A real fillet meets the faces beside
        it tangentially, so the turn onto them is about half its own facet step - not a full step."""
        rop = self._region_of_patch(regions)
        adj = self.m.face_adjacency
        pa, pb = self.patch_of_tri[adj[:, 0]], self.patch_of_tri[adj[:, 1]]
        ev = self.V[self.m.face_adjacency_edges[:, 1]] - self.V[self.m.face_adjacency_edges[:, 0]]
        ev = ev / np.maximum(np.linalg.norm(ev, axis=1, keepdims=True), 1e-30)
        out = []
        for i, r in enumerate(regions):
            if r.kind != "cylinder" or len(r.patches) > 4:
                out.append(r); continue
            pts = r.patches
            inner = max([ang for p in pts for q, (ang, _) in self.padj[p].items() if q in pts] or [0.0])
            sel = np.isin(pa, list(pts)) ^ np.isin(pb, list(pts))
            turns = []
            for k in np.nonzero(sel)[0]:
                if abs(float(ev[k] @ r.prim.a)) < 0.95:
                    continue                                   # not along the axis: an end, not a side
                p, q = (pa[k], pb[k]) if pa[k] in pts else (pb[k], pa[k])
                if regions[rop[q]].kind != "plane":
                    continue
                turns.append(self.padj[p][q][0])
            if inner > 0 and turns and min(turns) > 0.75 * inner:
                for p in pts:                                  # flat faces after all
                    pr = fit_plane(self.V[self.pverts[p]])
                    out.append(Region("plane", pr, [p], float(np.sign(pr.n @ self.pnormal[p]) or 1.0)))
                if self.verbose:
                    print(f"  not a fillet (no tangent neighbour): {r.prim}")
            else:
                out.append(r)
        return out

    def _absorb_small(self, regions):
        """A small curved region that lies entirely on a much bigger neighbour's surface belongs to it
        (one ring of a coarse torus is exactly a cone, but it is still part of the torus)."""
        loose = math.cos(2 * math.acos(min(1, self.cos_norm)))
        for _ in range(3):
            rop = self._region_of_patch(regions)
            moved = False
            for i, r in enumerate(regions):
                if r.kind == "plane" or not r.patches or len(r.patches) > 8:
                    continue
                cands = {rop[q] for p in r.patches for q in self.padj[p]} - {i}
                for j in sorted(cands, key=lambda j: -len(regions[j].patches)):
                    rj = regions[j]
                    if rj.kind == "plane" or len(rj.patches) < 2 * len(r.patches) or rj.kind == r.kind:
                        continue
                    if all(self._fits(rj.prim, rj.sign, p, tol=2 * self.tol, cos_norm=loose) for p in r.patches):
                        rj.patches |= r.patches
                        r.patches = set()
                        new = refit(rj.prim, self._region_points(rj.patches))
                        if new is not None and np.abs(new.dist(self._region_points(rj.patches))).max() <= 2 * self.tol:
                            rj.prim = new
                        moved = True
                        break
            regions = [r for r in regions if r.patches]
            if not moved:
                break
        return regions

    def _sliver_fits(self, prim, sign, p):
        """A small skewed triangle lying exactly on the surface: its tilt may reach the surface's turn across it."""
        P = self.V[self.pverts[p]]
        if np.abs(prim.dist(P)).max() > 2 * self.tol:
            return False
        Nv = prim.normal(P)
        spread = math.acos(min(1.0, max(-1.0, float((Nv @ Nv.T).min()))))
        if spread > self.max_spread:
            return False
        c = float(unit(Nv.mean(0) * sign) @ self.pnormal[p])
        return self.pneedle[p] or c >= math.cos(spread + math.radians(2))

    def _absorb_slivers(self, regions):
        """Small planar leftovers that actually lie on a neighbouring curved surface."""
        loose = math.cos(2 * math.acos(min(1, self.cos_norm)))
        for _ in range(3):
            rop = self._region_of_patch(regions)
            moved = False
            for i, r in enumerate(regions):
                if r.kind != "plane" or len(r.patches) != 1:
                    continue
                p = next(iter(r.patches))
                for nb in self.padj[p]:
                    rj = regions[rop[nb]]
                    if rj.kind == "plane" or not rj.patches:
                        continue
                    ra = self.parea[list(rj.patches)]
                    if self.parea[p] > 0.25 * ra.sum() or self.parea[p] > 8 * np.median(ra):
                        continue
                    if self._fits(rj.prim, rj.sign, p, tol=2 * self.tol, cos_norm=loose) or \
                            (self.parea[p] < 0.02 * ra.sum() and self._sliver_fits(rj.prim, rj.sign, p)):
                        rj.patches.add(p); r.patches = set(); moved = True
                        break
            regions = [r for r in regions if r.patches]
            if not moved:
                return regions
        return regions


def _min_width(P, n):
    """Narrowest in-plane extent of a flat point set (rotating calipers on its hull)."""
    from scipy.spatial import ConvexHull
    from .fit import perp_basis
    e1, e2 = perp_basis(n)
    uv = np.column_stack([P @ e1, P @ e2])
    try:
        h = uv[ConvexHull(uv).vertices]
    except Exception:
        return 0.0
    best = np.inf
    for k in range(len(h)):
        d = h[(k + 1) % len(h)] - h[k]
        L = np.linalg.norm(d)
        if L < 1e-12:
            continue
        nn = np.array([-d[1], d[0]]) / L
        pr = (h - h[k]) @ nn
        best = min(best, pr.max() - pr.min())
    return float(best)


def flag_unresolved(seg, regions):
    """Mark flat regions that are really leftover facets of a curved surface we could not fit."""
    rop = seg._region_of_patch(regions)
    edges = seg.m.edges_unique_length
    thr = 1.5 * float(np.median(edges))
    width = {}
    def w(i):
        if i not in width:
            r = regions[i]
            width[i] = _min_width(seg._region_points(r.patches), r.prim.n)
        return width[i]
    # a leftover facet of a curved face turns onto its neighbours by about one facet step of this
    # file; a strip that turns much more sharply is a chamfer or similar flat face in its own right
    bend = min(seg.a_bend, 2.0 * seg.est_step) if seg.est_step else seg.a_bend
    for i, r in enumerate(regions):
        r.unresolved = False
        if r.kind != "plane" or len(r.patches) != 1:
            continue
        p = next(iter(r.patches))
        nbs = {rop[q] for q, (ang, _) in seg.padj[p].items()
               if seg.a_flat < ang <= bend and regions[rop[q]].kind == "plane"}
        if not nbs:
            continue
        nw = float(np.median([w(j) for j in nbs]))
        r.unresolved = w(i) < thr or w(i) < 3 * nw
    return regions


def load_mesh(path):
    m = trimesh.load(path, force="mesh", process=True)
    m.update_faces(m.nondegenerate_faces(height=1e-9))
    m.update_faces(m.unique_faces())
    m.remove_unreferenced_vertices()
    m.merge_vertices()
    return m
