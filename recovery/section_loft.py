"""Deterministic native BRep lofts with explicit representation policy.

A continuous loft refits the support between supplied sections. It is not an
exact same-domain face merge; callers must measure the resulting geometry.
"""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class SectionLoftPlan(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, allow_inf_nan=False)
    operation: Literal['loft_measured_sections'] = 'loft_measured_sections'
    representation: Literal['continuous', 'ruled'] = 'continuous'
    precision_mm: float = Field(default=1e-4, gt=0, le=1e-3)
    solid: bool = True
    max_degree: Literal[3] = 3
    align_compatible_edges: bool = True


def construct_section_loft(wires, plan: SectionLoftPlan):
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    from .occ_tools import faces_of, face_info, edges_of, solid_checks
    from collections import Counter
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_BSplineSurface
    if not isinstance(plan, SectionLoftPlan):
        raise TypeError('validated SectionLoftPlan required')
    wires = tuple(wires)
    if not 2 <= len(wires) <= 256:
        raise ValueError('bounded loft requires 2–256 section wires')
    loft = BRepOffsetAPI_ThruSections(plan.solid, plan.representation == 'ruled', plan.precision_mm)
    loft.CheckCompatibility(plan.align_compatible_edges)
    loft.SetMaxDegree(plan.max_degree)
    for wire in wires:
        loft.AddWire(wire)
    loft.Build()
    if not loft.IsDone():
        raise RuntimeError('OCCT measured-section loft failed')
    shape = loft.Shape()
    checks = solid_checks(shape)
    if not checks['valid']:
        raise RuntimeError('Measured-section loft is not a valid native BRep')
    if plan.solid and (not checks['closed_solid'] or checks['solids'] != 1):
        raise RuntimeError('Measured-section loft is not one valid closed solid')
    report = {
        'plan': plan.model_dump(),
        'classification': 'section_support_refit' if plan.representation == 'continuous' else 'piecewise_ruled_support',
        'exact_same_domain_merge': False,
        'section_count': len(wires),
        'input_boundary_edge_counts': [len(edges_of(wires[0])), len(edges_of(wires[-1]))],
        'native_face_count': len(faces_of(shape)),
        'native_surface_types': dict(Counter(face_info(face)['type'] for face in faces_of(shape))),
        'kernel_checks': checks,
        'source_geometry_modified': False,
        'requires_independent_deviation_validation': True,
    }
    splines = []
    for face_index, face in enumerate(faces_of(shape)):
        surface = BRepAdaptor_Surface(face)
        if surface.GetType() == GeomAbs_BSplineSurface:
            spline = surface.BSpline()
            splines.append({'face_index': face_index, 'u_degree': spline.UDegree(), 'v_degree': spline.VDegree(),
                            'u_poles': spline.NbUPoles(), 'v_poles': spline.NbVPoles(),
                            'pole_count': spline.NbUPoles() * spline.NbVPoles()})
    report['native_bspline_complexity'] = {'faces': splines, 'total_poles': sum(row['pole_count'] for row in splines)}
    return shape, report


def correspond_periodic_sections(reference_wire, curves):
    """Trim periodic star-shaped XY curves at the reference wire's exact seams.

    This changes parameter correspondence, not the supplied section curves.
    All wires receive the same ordered edge intervals and traversal direction.
    """
    import math
    import numpy as np
    from scipy.optimize import brentq
    from OCP.BRepTools import BRepTools_WireExplorer
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire
    explorer = BRepTools_WireExplorer(reference_wire)
    vertices = []
    while explorer.More():
        point = BRep_Tool.Pnt_s(explorer.CurrentVertex())
        vertices.append((point.X(), point.Y()))
        explorer.Next()
    if len(vertices) < 3:
        raise ValueError('Reference requires at least three ordered angular intervals')
    angles = np.unwrap(np.arctan2(np.asarray(vertices + vertices[:1])[:, 1],
                                 np.asarray(vertices + vertices[:1])[:, 0]))
    direction = 1 if angles[-1] > angles[0] else -1
    if abs(abs(angles[-1] - angles[0]) - 2 * math.pi) > 1e-7 or np.any(direction * np.diff(angles) <= 1e-9):
        raise ValueError('Reference boundary is not a monotone single angular circuit')
    wires = [reference_wire]
    records = []
    for section_index, curve in enumerate(curves, 1):
        if not curve.IsPeriodic():
            raise ValueError('Section curve must be native periodic geometry')
        first, last = curve.FirstParameter(), curve.LastParameter()
        parameters = np.linspace(first, last, 2049)
        points = np.array([(curve.Value(float(u)).X(), curve.Value(float(u)).Y()) for u in parameters])
        theta = np.unwrap(np.arctan2(points[:, 1], points[:, 0]))
        if np.any(np.diff(theta) <= 0) or abs(theta[-1] - theta[0] - 2 * math.pi) > 1e-6:
            raise ValueError('Section is not a monotone single angular circuit')
        def parameter_at(angle):
            turns = math.floor((angle - theta[0]) / (2 * math.pi))
            target = angle - turns * 2 * math.pi
            if abs(target - theta[0]) < 1e-12:
                return first + turns * (last - first)
            index = int(np.searchsorted(theta, target))
            lo = parameters[index - 1]
            hi = parameters[index]
            def residual(u):
                point = curve.Value(float(u))
                value = math.atan2(point.Y(), point.X()) - target
                return math.atan2(math.sin(value), math.cos(value))
            return brentq(residual, lo, hi, xtol=1e-12) + turns * (last - first)
        maker = BRepBuilderAPI_MakeWire()
        trims = []
        for edge_index, (a, b) in enumerate(zip(angles, angles[1:])):
            u, v = parameter_at(a), parameter_at(b)
            edge = BRepBuilderAPI_MakeEdge(curve, min(u, v), max(u, v)).Edge()
            if direction < 0:
                edge.Reverse()
            maker.Add(edge)
            trims.append({'edge_interval': edge_index, 'parameters': [u, v]})
        if not maker.IsDone():
            raise RuntimeError('Corresponding section wire did not connect')
        wires.append(maker.Wire())
        records.append({'section': section_index, 'edge_trims': trims})
    return wires, {'method': 'exact periodic curve trims at ordered reference-boundary angular seams',
                   'reference_angles_radians': angles.tolist(), 'traversal_direction': direction,
                   'sections': records, 'section_curves_refitted': False}
