"""Exact C0 composition of compatible native ruled B-spline supports.

The operation retains profile creases as internal knots. One BRep face does not
imply a differentiable surface across those knots.
"""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class JoinRuledSupportPlan(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, allow_inf_nan=False)
    operation: Literal['join_compatible_ruled_supports'] = 'join_compatible_ruled_supports'
    continuity: Literal['C0_preserve_profile'] = 'C0_preserve_profile'


class SmoothProfileSupportPlan(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, allow_inf_nan=False)
    operation: Literal['round_internal_profile_knots'] = 'round_internal_profile_knots'
    continuity: Literal['C1'] = 'C1'
    max_displacement_mm: float = Field(default=5e-7,gt=0,le=5e-7)


def smooth_composed_support(surface,plan:SmoothProfileSupportPlan|None=None):
    """Local OCCT knot removal with a global common-basis displacement bound."""
    import numpy as np
    plan=SmoothProfileSupportPlan() if plan is None else plan
    if not isinstance(plan,SmoothProfileSupportPlan):raise TypeError('validated SmoothProfileSupportPlan required')
    budget_mm=plan.max_displacement_mm
    if surface.IsURational() or surface.IsVRational() or surface.VDegree()!=1:
        raise ValueError('C1 profile smoothing requires polynomial ruled-strip composition')
    result=surface.Copy();result.IncreaseDegree(surface.UDegree(),3)
    corners=list(surface.VKnots())[1:-1];local_budget=budget_mm/max(8*len(corners),1);operations=[]
    span=max(surface.Pole(u,v).Distance(surface.Pole(u,v+1)) for u in range(1,surface.NbUPoles()+1) for v in range(1,surface.NbVPoles()))
    for corner in corners:
        index=int(np.argmin(abs(np.asarray(list(result.VKnots()))-corner)))+1
        if result.RemoveVKnot(index,2,local_budget):
            operations.append({'v':corner,'localized':False});continue
        delta=min(.01,budget_mm/(max(span,1e-12)*max(8*len(corners),1)))
        if delta<1e-9:raise ValueError('Localized C1 knot span is below stable parameter resolution')
        result.InsertVKnot(corner-delta,2,1e-12,False);result.InsertVKnot(corner+delta,2,1e-12,False)
        index=int(np.argmin(abs(np.asarray(list(result.VKnots()))-corner)))+1
        if not result.RemoveVKnot(index,2,local_budget):raise RuntimeError('OCCT could not remove the C0 profile knot within budget')
        operations.append({'v':corner,'localized':True,'parameter_half_width':delta})
    if not result.IsCNv(1):raise RuntimeError('Result is not genuinely C1 across the profile')
    original=surface.Copy();original.IncreaseDegree(surface.UDegree(),3);comparison=result.Copy()
    knots=sorted(set(list(original.VKnots())+list(comparison.VKnots())))
    for knot in knots[1:-1]:
        original.InsertVKnot(knot,3,1e-12,False);comparison.InsertVKnot(knot,3,1e-12,False)
    if original.NbVPoles()!=comparison.NbVPoles() or list(original.VKnots())!=list(comparison.VKnots()):
        raise RuntimeError('Common profile basis comparison failed')
    bound=max(original.Pole(u,v).Distance(comparison.Pole(u,v)) for u in range(1,original.NbUPoles()+1) for v in range(1,original.NbVPoles()+1))
    endpoint=max(surface.Pole(u,v).Distance(result.Pole(u,1 if v==1 else result.NbVPoles())) for u in range(1,surface.NbUPoles()+1) for v in (1,surface.NbVPoles()))
    if bound>budget_mm or endpoint>1e-12:raise RuntimeError('C1 support exceeds its global control-hull or endpoint bound')
    return result,{'operation':'local_OCCT_profile_knot_removal','plan':plan.model_dump(),'classification':'bounded C1 surface approximation',
                   'budget_mm':budget_mm,'common_basis_control_hull_bound_mm':bound,'endpoint_max_mm':endpoint,
                   'genuine_C1_profile':True,'u_basis_unchanged':True,'v_degree':3,'v_poles':result.NbVPoles(),
                   'knot_operations':operations}


def join_ruled_supports(faces, plan: JoinRuledSupportPlan):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_BSplineSurface
    from OCP.Geom import Geom_BSplineSurface
    from OCP.TColgp import TColgp_Array2OfPnt
    from OCP.TColStd import TColStd_Array2OfReal, TColStd_Array1OfReal, TColStd_Array1OfInteger
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepTools import BRepTools
    import numpy as np
    if not isinstance(plan, JoinRuledSupportPlan):
        raise TypeError('validated JoinRuledSupportPlan required')
    faces = tuple(faces)
    if not 2 <= len(faces) <= 32:
        raise ValueError('Support join requires 2–32 adjacent strips')
    surfaces = []
    for face in faces:
        adaptor = BRepAdaptor_Surface(face)
        if adaptor.GetType() != GeomAbs_BSplineSurface:
            raise ValueError('Only explicit native B-spline supports are supported')
        surface = adaptor.BSpline()
        if not np.allclose(BRepTools.UVBounds_s(face),surface.Bounds(),rtol=0,atol=1e-12):
            raise ValueError('Strip must use the full rectangular support domain')
        if surface.VDegree() != 1 or surface.NbVPoles() != 2 or surface.IsUPeriodic() or surface.IsVPeriodic():
            raise ValueError('Each strip must be a bounded degree-one ruled support in V')
        surfaces.append(surface)
    first = surfaces[0]
    for previous, surface in zip(surfaces, surfaces[1:]):
        if (surface.UDegree() != first.UDegree() or surface.NbUPoles() != first.NbUPoles()
                or list(surface.UKnots()) != list(first.UKnots())
                or list(surface.UMultiplicities()) != list(first.UMultiplicities())):
            raise ValueError('Strip U parameter bases are incompatible')
        for u in range(1, first.NbUPoles() + 1):
            if previous.Pole(u, 2).Distance(surface.Pole(u, 1)) > 1e-12 or abs(previous.Weight(u, 2) - surface.Weight(u, 1)) > 1e-12:
                raise ValueError('Adjacent strips do not share identical boundary control rows')
    nu, nv = first.NbUPoles(), len(surfaces) + 1
    poles = TColgp_Array2OfPnt(1, nu, 1, nv)
    weights = TColStd_Array2OfReal(1, nu, 1, nv)
    for v in range(1, nv + 1):
        surface, row = (first, 1) if v == 1 else (surfaces[v - 2], 2)
        for u in range(1, nu + 1):
            poles.SetValue(u, v, surface.Pole(u, row))
            weights.SetValue(u, v, surface.Weight(u, row))
    knots = TColStd_Array1OfReal(1, nv)
    mults = TColStd_Array1OfInteger(1, nv)
    for v in range(1, nv + 1):
        knots.SetValue(v, float(v - 1))
        mults.SetValue(v, 2 if v in (1, nv) else 1)
    result = Geom_BSplineSurface(poles, weights, first.UKnots(), knots,
                                first.UMultiplicities(), mults, first.UDegree(), 1, False, False)
    maximum = 0.0
    # Algebraic basis/row equality establishes the representation identity;
    # native evaluations independently detect implementation/indexing mistakes.
    for strip, surface in enumerate(surfaces):
        u0, u1, v0, v1 = surface.Bounds()
        for u in np.linspace(u0, u1, 65):
            for t in np.linspace(0, 1, 17):
                maximum = max(maximum, surface.Value(float(u), float(v0 + t * (v1 - v0))).Distance(result.Value(float(u), float(strip + t))))
    if maximum > 1e-9:
        raise RuntimeError('Composed support failed native representation identity check')
    maker = BRepBuilderAPI_MakeFace(result, 1e-7)
    if not maker.IsDone():
        raise RuntimeError('Composed support face construction failed')
    return maker.Face(), {'plan': plan.model_dump(), 'input_faces': len(faces), 'output_faces': 1,
                         'u_degree': result.UDegree(), 'v_degree': 1, 'u_poles': nu, 'v_poles': nv,
                         'internal_v_knots': list(range(1, len(surfaces))), 'internal_knot_multiplicity': 1,
                         'native_identity_max_mm': maximum, 'profile_modified': False,
                         'smoothness_claimed': 'C0 only; original profile creases remain',
                         'classification': 'exact compatible support composition; no geometric refit'}


def join_native_flank_faces(shape, thread_plan, smooth_flanks=False):
    """Compose final trimmed flank faces after all material-changing booleans.

    Existing 3D boundaries and trims are retained. V coordinates are translated
    into the exact composite chart before OCCT same-domain face unification.
    """
    import math
    import numpy as np
    from collections import Counter
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy, BRepBuilderAPI_MakeFace
    from OCP.BRep import BRep_Tool, BRep_Builder
    from OCP.Geom import Geom_BSplineSurface
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    from OCP.TopAbs import TopAbs_FORWARD
    from OCP.gp import gp_Vec2d
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    from OCP.TopTools import TopTools_IndexedMapOfShape
    from .occ_tools import faces_of, edges_of, solid_checks
    if thread_plan.profile_points_mm is None:
        raise ValueError('Explicit measured profile required')
    result = BRepBuilderAPI_Copy(shape, True, False).Shape()
    faces = faces_of(result)
    profile = np.asarray(thread_plan.profile_points_mm)
    start = -math.sqrt(2)*thread_plan.pitch_mm
    mapped = {}
    for index, face in enumerate(faces):
        location = TopLoc_Location()
        surface = BRep_Tool.Surface_s(face, location)
        if not isinstance(surface, Geom_BSplineSurface) or surface.VDegree() != 1 or surface.NbVPoles() != 2:
            continue
        if not location.IsIdentity():
            raise ValueError('Native support composition requires baked local geometry')
        z = surface.Pole(1, 1).Z() - start
        matches = np.flatnonzero(abs(profile[:-1, 0] - z) < 1e-6)
        if len(matches) == 1 and abs(surface.Pole(1, 2).Z() - start - profile[matches[0]+1, 0]) < 1e-6:
            key = int(matches[0])
            if key in mapped:
                raise ValueError('Expected one native trimmed face for each measured strip')
            mapped[key] = index
    signs = np.sign(np.where(abs(np.diff(profile[:, 1])) <= 1e-6, 0, np.diff(profile[:, 1])))
    groups = [];begin = 0
    for end in range(1, len(signs)+1):
        if end == len(signs) or signs[end] != signs[begin]:
            if signs[begin] != 0 and end-begin > 1:
                groups.append(list(range(begin, end)))
            begin = end
    if len(groups) != 2 or any(key not in mapped for group in groups for key in group):
        raise ValueError('Final native flank supports do not match the two measured profile groups')
    builder = BRep_Builder();operations = [];internal_edges = set()
    edge_map = TopTools_IndexedMapOfShape()
    for edge in edges_of(result):edge_map.Add(edge)
    for group in groups:
        original_faces = [faces[mapped[key]] for key in group]
        support_faces = [BRepBuilderAPI_MakeFace(BRep_Tool.Surface_s(face), 1e-7).Face() for face in original_faces]
        joined, operation = join_ruled_supports(support_faces, JoinRuledSupportPlan())
        support = BRep_Tool.Surface_s(joined)
        if smooth_flanks:
            support,smoothing=smooth_composed_support(support)
            operation['smoothing']=smoothing
            operation['profile_modified']=True
            operation['smoothness_claimed']='C1 across profile; bounded local corner rounding'
            operation['classification']='compatible support composition plus bounded C1 approximation'
        captures = [];counts = Counter()
        for strip, face in enumerate(original_faces):
            for edge in edges_of(face):
                counts[edge_map.FindIndex(edge)] += 1
                forward = TopoDS.Edge_s(edge.Oriented(TopAbs_FORWARD))
                curve = BRep_Tool.CurveOnSurface_s(forward, face, 0., 0.).Copy()
                curve.Translate(gp_Vec2d(0, strip))
                other = None
                if BRep_Tool.IsClosed_s(forward, face):
                    other = BRep_Tool.CurveOnSurface_s(TopoDS.Edge_s(forward.Reversed()), face, 0., 0.).Copy()
                    other.Translate(gp_Vec2d(0, strip))
                captures.append((face, forward, curve, other, BRep_Tool.Range_s(forward, face), BRep_Tool.Tolerance_s(forward)))
        internal_edges.update(index for index, count in counts.items() if count == 2)
        for face in original_faces:
            builder.UpdateFace(face, support, TopLoc_Location(), BRep_Tool.Tolerance_s(face))
        for face, edge, curve, other, bounds, tolerance in captures:
            if other is None:builder.UpdateEdge(edge, curve, face, tolerance)
            else:builder.UpdateEdge(edge, curve, other, face, tolerance)
            builder.Range(edge, face, *bounds)
        operations.append({**operation, 'profile_strip_indices': group,
                           'native_input_face_indices': [mapped[key] for key in group],
                           'pcurve_map': 'U unchanged; V translated by ordered strip index; 3D curves unchanged'})
    unify = ShapeUpgrade_UnifySameDomain(result, False, True, False)
    for index in range(1, edge_map.Extent()+1):
        if index not in internal_edges:unify.KeepShape(edge_map.FindKey(index))
    unify.SetLinearTolerance(1e-7);unify.Build()
    result = unify.Shape()
    checks = solid_checks(result)
    if not checks['closed_solid'] or checks['solids'] != 1:
        raise RuntimeError(f'Composed final BRep failed solid checks: {checks}')
    before, after = len(faces), len(faces_of(result))
    expected = sum(len(group)-1 for group in groups)
    if before-after != expected:
        raise RuntimeError(f'Expected exactly {expected} flank-face reduction, got {before-after}')
    return result, {'operation': 'compose_final_trimmed_flank_supports', 'groups': operations,
                    'before_faces': before, 'after_faces': after, 'kernel_checks': checks,
                    'other_boundaries_kept': True, 'profile_modified': smooth_flanks}
