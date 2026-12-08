"""Bounded reuse of OCCT shared cylinder intersection curves and pcurves.

This adapter does not fit supports or replace topology construction. It only
supplies one shared edge for an unambiguous, fully covered closed boundary.
"""
from __future__ import annotations
import numpy as np
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace
from OCP.Geom import Geom_CylindricalSurface
from OCP.GeomAPI import GeomAPI_ProjectPointOnCurve, GeomAPI_ProjectPointOnSurf
from OCP.IntTools import IntTools_FaceFace
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Pnt


def _point(x):
    return gp_Pnt(*map(float, x))


def _polyline_distance(points, boundary):
    a, d = boundary[:-1], np.diff(boundary, axis=0)
    lengths = np.sum(d*d, axis=1)
    if np.any(lengths <= 1e-30):
        return float('inf')
    t = np.clip(np.sum((points[:, None]-a)*d, axis=2)/lengths, 0., 1.)
    return float(np.linalg.norm(points[:, None]-a-t[..., None]*d, axis=2).min(axis=1).max())


def _intersection_branches(first, second):
    operation = IntTools_FaceFace()
    operation.SetParameters(True, True, True, 1e-9)
    operation.Perform(BRepBuilderAPI_MakeFace(first, 1e-7).Face(),
                      BRepBuilderAPI_MakeFace(second, 1e-7).Face())
    if not operation.IsDone():
        return []
    return [operation.Lines().Value(i) for i in range(1, operation.Lines().Length()+1)]


def closed_cylinder_edge(first, second, points, *, closed, fit_budget, chord_budget):
    """Return (edge or None, evidence); never enlarge a carried tolerance.

    Source vertices must match one branch within the original support-fit
    budget. Both polygon/curve directions retain the builder's existing chord
    allowance. Whole-solid source fidelity is independently checked downstream.
    """
    report = {'accepted': False, 'fit_budget_mm': float(fit_budget),
              'boundary_chord_budget_mm': float(chord_budget),
              'curve_tolerance_mm': 1e-7, 'approximation_tolerance_mm': 1e-9}
    def decline(reason):
        report['reason'] = reason
        return None, report
    if not closed:
        return decline('open boundary')
    if not all(isinstance(s, Geom_CylindricalSurface) for s in (first, second)):
        return decline('unsupported support pair')
    points = np.asarray(points, dtype=float)
    if len(points) < 9 or not np.isfinite(points).all() or fit_budget <= 0 or chord_budget <= 0:
        return decline('insufficient boundary or invalid budget')
    boundary = points if np.linalg.norm(points[0]-points[-1]) <= 1e-12 else np.vstack([points, points[0]])
    directions = [np.array(s.Axis().Direction().Coord()) for s in (first, second)]
    if np.linalg.norm(np.cross(*directions)) <= 1e-3:
        return decline('parallel or near-tangent axes')
    try:
        matches = []
        branches = _intersection_branches(first, second)
        report['intersection_branches'] = len(branches)
        for index, branch in enumerate(branches):
            curve = branch.Curve()
            if curve is None or not curve.IsClosed() or branch.FirstCurve2d() is None or branch.SecondCurve2d() is None:
                continue
            lo, hi = curve.FirstParameter(), curve.LastParameter()
            if not np.isfinite([lo, hi]).all() or hi <= lo:
                continue
            projections = [GeomAPI_ProjectPointOnCurve(_point(p), curve) for p in boundary]
            if not all(p.NbPoints() for p in projections):
                continue
            residual = max(p.LowerDistance() for p in projections)
            if residual <= fit_budget:
                matches.append((index, branch, residual, np.array([p.LowerDistanceParameter() for p in projections])))
        report['matching_branches'] = len(matches)
        if len(matches) != 1:
            return decline('no unique branch within source fit budget')
        index, branch, residual, parameters = matches[0]
        curve = branch.Curve(); lo, hi = curve.FirstParameter(), curve.LastParameter(); period = hi-lo
        increments = (np.diff(parameters)+period/2) % period-period/2
        turn = float(increments.sum()/period)
        if abs(abs(turn)-1.) > 1e-6 or np.max(np.abs(increments)) >= period/4:
            return decline('boundary does not cover one complete branch')
        if np.min(increments*np.sign(turn)) < -1e-9*period:
            return decline('boundary reverses along branch')
        samples = np.linspace(lo, hi, 257)
        positions = np.array([curve.Value(t).Coord() for t in samples])
        reverse = _polyline_distance(positions, boundary)
        polygon_sites = np.vstack([boundary[:-1]+fraction*np.diff(boundary, axis=0) for fraction in (0., .25, .5, .75)])
        forward = max(GeomAPI_ProjectPointOnCurve(_point(p), curve).LowerDistance() for p in polygon_sites)
        report.update(branch_index=index, source_vertex_to_curve_max_mm=float(residual),
                      source_polygon_to_curve_max_mm=float(forward), curve_to_source_polygon_max_mm=float(reverse),
                      boundary_turns=turn, curve_parameter_range=[lo, hi])
        if max(forward, reverse) > chord_budget:
            return decline('bidirectional boundary chord budget exceeded')
        pcurves = [branch.FirstCurve2d(), branch.SecondCurve2d()]
        physical = pcurve_gap = 0.; minimum_cross = 1.
        for t, xyz in zip(samples, positions):
            point = _point(xyz); normals = []
            for surface, pc in zip((first, second), pcurves):
                uv = pc.Value(t)
                pcurve_gap = max(pcurve_gap, point.Distance(surface.Value(uv.X(), uv.Y())))
                physical = max(physical, GeomAPI_ProjectPointOnSurf(point, surface).LowerDistance())
                axis = np.array(surface.Axis().Direction().Coord()); origin = np.array(surface.Location().Coord())
                radial = xyz-origin; radial -= (radial@axis)*axis
                normals.append(radial/np.linalg.norm(radial))
            minimum_cross = min(minimum_cross, float(np.linalg.norm(np.cross(*normals))))
        report.update(physical_support_gap_mm=physical, paired_pcurve_gap_mm=pcurve_gap,
                      minimum_surface_normal_cross=minimum_cross, validation_curve_sites=257)
        if minimum_cross <= 1e-3:
            return decline('tangent or near-tangent intersection')
        if max(physical, pcurve_gap) > 1e-7:
            return decline('shared representation exceeds unchanged edge tolerance')
        maker = BRepBuilderAPI_MakeEdge(curve)
        if not maker.IsDone():
            return decline('kernel edge construction failed')
        edge = maker.Edge(); builder = BRep_Builder(); tolerance = BRep_Tool.Tolerance_s(edge)
        if tolerance > 1e-7:
            return decline('kernel edge tolerance exceeds limit')
        for surface, pc in zip((first, second), pcurves):
            builder.UpdateEdge(edge, pc, surface, TopLoc_Location(), tolerance)
        if BRep_Tool.Tolerance_s(edge) != tolerance:
            return decline('pcurve attachment changed edge tolerance')
        report.update(accepted=True, method='OCCT shared cylinder intersection with paired pcurves',
                      supports_unchanged=True, source_vertices_unchanged=True)
        return (TopoDS.Edge_s(edge.Reversed()) if turn < 0 else edge), report
    except Exception as error:
        return decline('kernel intersection declined: '+type(error).__name__)
