"""Exact finite trim representation for periodic analytic STEP faces.

An infinite 2D line can lose its selected periodic branch when exchanged as a
STEP line. Its finite degree-one B-spline has identical UV values and retains
that branch. Split closed analytic domains with OCCT's existing algorithm so
that a seam does not need two differently shifted uses of the same edge.
"""
from OCP.BRep import BRep_Tool, BRep_Builder
from OCP.BRepAdaptor import BRepAdaptor_Curve2d
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.Geom import Geom_ConicalSurface, Geom_CylindricalSurface
from OCP.Geom2d import Geom2d_Line, Geom2d_TrimmedCurve
from OCP.Geom2dConvert import Geom2dConvert
from OCP.ShapeUpgrade import ShapeUpgrade_ShapeDivideClosed
from OCP.TopAbs import TopAbs_EDGE, TopAbs_VERTEX, TopAbs_FACE, TopAbs_FORWARD
from OCP.TopExp import TopExp
from OCP.TopTools import TopTools_IndexedMapOfShape
from OCP.TopoDS import TopoDS
from .occ_tools import faces_of, edges_of


def _finite_lines(result):

    count = 0
    builder = BRep_Builder()
    for face in faces_of(result):
        # PCurve pair ordering is defined on the forward surface. A reversed
        # topological face reverses lookup, but UpdateEdge stores the same pair.
        # Normalize only this local wrapper, leaving the shape orientation intact.
        face = TopoDS.Face_s(face.Oriented(TopAbs_FORWARD))
        surface = BRep_Tool.Surface_s(face)
        while hasattr(surface, 'BasisSurface'):
            surface = surface.BasisSurface()
        if not isinstance(surface, (Geom_ConicalSurface, Geom_CylindricalSurface)):
            continue
        edges = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(face, TopAbs_EDGE, edges)
        for index in range(1, edges.Extent() + 1):
            edge = TopoDS.Edge_s(edges.FindKey(index))
            edge.Orientation(TopAbs_FORWARD)
            curve = BRep_Tool.CurveOnSurface_s(edge, face, 0., 0.)
            if not isinstance(curve, Geom2d_Line):
                continue
            adaptor = BRepAdaptor_Curve2d(edge, face)
            first, last = adaptor.FirstParameter(), adaptor.LastParameter()
            finite = Geom2dConvert.CurveToBSplineCurve_s(Geom2d_TrimmedCurve(curve, first, last))
            tolerance = BRep_Tool.Tolerance_s(edge)
            if BRep_Tool.IsClosed_s(edge, face):
                other = BRep_Tool.CurveOnSurface_s(TopoDS.Edge_s(edge.Reversed()), face, 0., 0.)
                finite_other = Geom2dConvert.CurveToBSplineCurve_s(Geom2d_TrimmedCurve(other, first, last))
                builder.UpdateEdge(edge, finite, finite_other, face, tolerance)
            else:
                builder.UpdateEdge(edge, finite, face, tolerance)
            count += 1
    return count


def _closed_analytic_faces(shape):
    """Use standard domain subdivision to avoid paired periodic seam uses."""
    targets = []
    for face in faces_of(shape):
        surface = BRep_Tool.Surface_s(face)
        while hasattr(surface, 'BasisSurface'):
            surface = surface.BasisSurface()
        if isinstance(surface, (Geom_ConicalSurface, Geom_CylindricalSurface)) and any(
                BRep_Tool.IsClosed_s(edge, face) for edge in edges_of(face)):
            targets.append(face)
    return targets


def _annotation_maxima(shape):
    values = {}
    for kind, name, cast in ((TopAbs_EDGE, 'edge_mm', TopoDS.Edge_s),
                             (TopAbs_VERTEX, 'vertex_mm', TopoDS.Vertex_s),
                             (TopAbs_FACE, 'face_mm', TopoDS.Face_s)):
        index = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, kind, index)
        values[name] = max((BRep_Tool.Tolerance_s(cast(index.FindKey(i)))
                           for i in range(1, index.Extent()+1)), default=0.)
    return values


def _bound_new_split_edges(shape, original_edges, bound):
    # OCCT's surface divider initializes new 3D iso-edges at 1e-5 even
    # when SetMaxTolerance is tighter. Tighten only these NEW edges after
    # adaptive physical verification; never raise existing annotations.
    from OCP.Adaptor3d import Adaptor3d_CurveOnSurface
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.GeomLib import GeomLib_CheckCurveOnSurface
    from OCP.ShapeFix import ShapeFix_ShapeTolerance
    from OCP.BRepLib import BRepLib
    targets = TopTools_IndexedMapOfShape()
    synchronized = 0
    for edge in edges_of(shape):
        if original_edges.Contains(edge):
            # Existing edges retain their saved annotations; the per-handle
            # audit below checks increases independently of the new-edge cap.
            continue
        needs_range = not BRep_Tool.SameRange_s(edge)
        if needs_range:
            # Independent 3D/UV intersection calculations can differ by tiny
            # parameter residuals. Reparameterize the UV interval to the 3D
            # interval, then verify its actual physical correspondence below.
            BRepLib.SameRange_s(edge, 1e-12)
            synchronized += 1
        if needs_range or BRep_Tool.Tolerance_s(edge) > bound + 1e-12:
            targets.Add(edge)
    maximum = 0.
    uses = 0
    for face in faces_of(shape):
        for edge in edges_of(face):
            if not targets.Contains(edge):
                continue
            check = GeomLib_CheckCurveOnSurface(BRepAdaptor_Curve(edge))
            check.Perform(Adaptor3d_CurveOnSurface(BRepAdaptor_Curve2d(edge, face), BRepAdaptor_Surface(face)))
            if not check.IsDone() or check.ErrorStatus() != 0 or check.MaxDistance() > bound * .1:
                raise ValueError('New periodic split edge exceeds existing physical precision')
            maximum = max(maximum, float(check.MaxDistance()))
            uses += 1
    tightened = 0
    for index in range(1, targets.Extent()+1):
        edge = TopoDS.Edge_s(targets.FindKey(index))
        if BRep_Tool.Tolerance_s(edge) > bound:
            ShapeFix_ShapeTolerance().SetTolerance(edge, bound, TopAbs_EDGE)
            tightened += 1
    return {'new_edges': targets.Extent(), 'range_synchronized_edges': synchronized, 'tightened_default_annotations': tightened, 'checked_edge_uses': uses,
            'adaptive_max_curve_pcurve_mm': maximum, 'existing_edge_budget_mm': bound,
            'operation': 'tighten kernel default on new iso edges after physical verification'}


def _annotation_snapshot(shape):
    snapshots = []
    for kind, cast in ((TopAbs_EDGE, TopoDS.Edge_s), (TopAbs_VERTEX, TopoDS.Vertex_s),
                       (TopAbs_FACE, TopoDS.Face_s)):
        index = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, kind, index)
        snapshots.append((kind, [(cast(index.FindKey(i)), BRep_Tool.Tolerance_s(cast(index.FindKey(i))))
                                 for i in range(1, index.Extent()+1)]))
    return snapshots


def _check_surviving_annotations(shape, snapshots):
    counts = {}
    for kind, rows in snapshots:
        index = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, kind, index)
        survived = 0
        for item, tolerance in rows:
            if index.Contains(item):
                survived += 1
                if BRep_Tool.Tolerance_s(item) > tolerance + 1e-12:
                    raise ValueError('Periodic splitting increased a surviving topology annotation')
        counts[kind.name] = survived
    return counts


def _bounded_periodic_tori(shape):
    """Keep seam-crossing toroidal geometry on exact finite rational supports.

    STEP writers discard rectangular trims on analytic torus supports. An
    exact rational support retains the finite domain. Project unchanged 3D
    curves using a scaled working copy to avoid OCCT's absolute precision floor.
    Exported geometry, original topology, vertices and annotations stay fixed.
    """
    import math
    from OCP.Geom import Geom_ToroidalSurface, Geom_RectangularTrimmedSurface, Geom_TrimmedCurve
    from OCP.GeomConvert import GeomConvert
    from OCP.GeomProjLib import GeomProjLib
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.TopLoc import TopLoc_Location
    from OCP.gp import gp_Trsf
    from OCP.Precision import Precision
    from .curve_consistency import curve_consistency
    from .occ_tools import face_info
    report = []
    builder = BRep_Builder()
    period = 2 * math.pi
    for original in faces_of(shape):
        face = TopoDS.Face_s(original.Oriented(TopAbs_FORWARD))
        surface = BRep_Tool.Surface_s(face)
        if not isinstance(surface, Geom_ToroidalSurface):
            continue
        from OCP.BRepTools import BRepTools
        bounds = BRepTools.UVBounds_s(face)
        if any(bounds[i+1]-bounds[i] >= period-1e-10 for i in (0, 2)):
            continue
        if not any(math.floor(bounds[i]/period) != math.floor(bounds[i+1]/period)
                   for i in (0, 2)):
            continue
        old_area = face_info(face)['area']
        records = []
        for edge in edges_of(face):
            edge = TopoDS.Edge_s(edge.Oriented(TopAbs_FORWARD))
            curve = BRep_Tool.Curve_s(edge, 0., 0.)
            adaptor = BRepAdaptor_Curve(edge)
            records.append((edge, curve, adaptor.FirstParameter(), adaptor.LastParameter(),
                            BRep_Tool.Tolerance_s(edge)))
        annotation_snapshot = _annotation_snapshot(face)
        vertices = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(face, TopAbs_VERTEX, vertices)
        positions = [BRep_Tool.Pnt_s(TopoDS.Vertex_s(vertices.FindKey(i))).Coord()
                     for i in range(1, vertices.Extent()+1)]
        wrapped = Geom_RectangularTrimmedSurface(surface, *bounds, True, True)
        rational = GeomConvert.SurfaceToBSplineSurface_s(wrapped)
        uv = rational.Bounds()
        center = rational.Value((uv[0]+uv[1])/2, (uv[2]+uv[3])/2)
        precision = 1e-10
        scale = Precision.Confusion_s()/precision
        transform = gp_Trsf()
        transform.SetScale(center, scale)
        work_surface = rational.Copy()
        work_surface.Transform(transform)
        projected = []
        for edge, curve, first, last, tolerance in records:
            work = curve.Copy()
            work.Transform(transform)
            if any(abs(curve.TransformedParameter(t, transform)-t) > 1e-12
                   for t in (first, last)):
                work = GeomConvert.CurveToBSplineCurve_s(Geom_TrimmedCurve(curve, first, last))
                work.Transform(transform)
            for i in range(9):
                t = first+(last-first)*i/8
                expected = curve.Value(t)
                expected.Transform(transform)
                if expected.Distance(work.Value(t)) > 1e-8:
                    raise ValueError('Working pcurve projection changed curve parameterization')
            pc = GeomProjLib.Curve2d_s(work, first, last, work_surface, precision*scale)
            if pc is None:
                raise ValueError('Bounded torus pcurve projection failed')
            projected.append((edge, curve, pc, first, last, tolerance))
        builder.UpdateFace(face, rational, TopLoc_Location(), BRep_Tool.Tolerance_s(face))
        for edge, curve, pc, first, last, tolerance in projected:
            builder.UpdateEdge(edge, pc, face, tolerance)
            builder.Range(edge, face, first, last)
            if BRep_Tool.Curve_s(edge, 0., 0.) != curve:
                raise ValueError('Bounded torus conversion changed a shared 3D curve')
        _check_surviving_annotations(face, annotation_snapshot)
        if positions != [BRep_Tool.Pnt_s(TopoDS.Vertex_s(vertices.FindKey(i))).Coord()
                         for i in range(1, vertices.Extent()+1)]:
            raise ValueError('Bounded torus conversion changed a vertex')
        budget = min(1e-7, min(record[-1] for record in records))
        audit = curve_consistency(face, bound_mm=budget)
        if (not audit['within_numerical_bound'] or audit['max_distance_mm'] > budget*.1
                or not BRepCheck_Analyzer(face, True, False, True).IsValid()):
            raise ValueError('Bounded torus support exceeds existing physical or exact precision')
        report.append({'geometric_family': 'torus',
                       'representation': 'exact bounded rational toroidal support',
                       'source_uv_bounds': list(bounds), 'area_before_mm2': old_area,
                       'area_after_mm2': face_info(face)['area'],
                       'max_curve_pcurve_mm': audit['max_distance_mm'],
                       'projection_target_mm': precision, 'working_scale': scale,
                       'original_3d_curves_preserved': True, 'vertices_preserved': True,
                       'tolerance_annotations_increased': False})
    return report


def finite_periodic_trims(shape):
    """Copy geometry; preserve supports, exact trim functions and tolerances."""
    before = _annotation_maxima(shape)
    original_faces = len(faces_of(shape))
    result = BRepBuilderAPI_Copy(shape, True, False).Shape()
    split_targets = _closed_analytic_faces(result)
    snapshots = _annotation_snapshot(result)
    count = _finite_lines(result)
    original_edges = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(result, TopAbs_EDGE, original_edges)
    from OCP.ShapeBuild import ShapeBuild_ReShape
    context = ShapeBuild_ReShape()
    for face in split_targets:
        split = ShapeUpgrade_ShapeDivideClosed(face)
        split.SetContext(context)
        split.SetPrecision(1e-9)
        split.SetMinTolerance(1e-9)
        split.SetMaxTolerance(min(before.values()))
        split.SetNbSplitPoints(1)
        split.Perform(False)
    result = context.Apply(result)
    count += _finite_lines(result)
    bounded = _bound_new_split_edges(result, original_edges, min(before['edge_mm'], 1e-7))
    bounded_tori = _bounded_periodic_tori(result)
    surviving = _check_surviving_annotations(result, snapshots)
    after = _annotation_maxima(result)
    if any(after[key] > before[key] + 1e-12 for key in before):
        raise ValueError(f'Periodic domain splitting increased a numerical tolerance: {before} -> {after}')
    if not BRepCheck_Analyzer(result, True, True, True).IsValid():
        raise ValueError('Finite periodic trim representation is not exact valid')
    return result, {'finite_line_pcurves': count, 'faces_before': original_faces,
                    'faces_after': len(faces_of(result)), 'annotation_maxima_before': before,
                    'annotation_maxima_after': after, 'new_split_edge_precision': bounded,
                    'bounded_toroidal_supports': bounded_tori,
                    'surviving_annotation_checks': surviving,
                    'tolerance_annotations_increased': False,
                    'geometry_operation': 'finite UV curves, analytic domain subdivision and exact bounded toroidal supports', 'closed_domain_split_points': 1, 'closed_analytic_faces_divided': len(split_targets),
                    'method': 'exact finite UV lines and standard periodic domain splitting'}




