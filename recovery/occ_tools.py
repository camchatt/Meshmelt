"""Shared OpenCascade helpers for the bench: read STEP, face census with
surface parameters, labelled tessellation, edge polylines, solid checks."""
import math
import numpy as np
from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE, TopAbs_EDGE, TopAbs_REVERSED, TopAbs_SOLID, TopAbs_SHELL
from OCP.TopTools import TopTools_IndexedMapOfShape
from OCP.TopoDS import TopoDS
from OCP.BRep import BRep_Tool
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepTools import BRepTools
from OCP.TopLoc import TopLoc_Location
from OCP.BRepAdaptor import BRepAdaptor_Surface, BRepAdaptor_Curve
from OCP.GeomAbs import (GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_Sphere,
                         GeomAbs_Torus, GeomAbs_BSplineSurface, GeomAbs_BezierSurface,
                         GeomAbs_SurfaceOfRevolution, GeomAbs_SurfaceOfExtrusion, GeomAbs_OffsetSurface)
from OCP.GCPnts import GCPnts_TangentialDeflection
from OCP.GProp import GProp_GProps
from OCP.BRepGProp import BRepGProp
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib

TYPE_NAMES = {GeomAbs_Plane: "plane", GeomAbs_Cylinder: "cylinder", GeomAbs_Cone: "cone",
              GeomAbs_Sphere: "sphere", GeomAbs_Torus: "torus", GeomAbs_BSplineSurface: "bspline",
              GeomAbs_BezierSurface: "bspline", GeomAbs_SurfaceOfRevolution: "revolution",
              GeomAbs_SurfaceOfExtrusion: "extrusion", GeomAbs_OffsetSurface: "offset"}


def read_step(path):
    r = STEPControl_Reader()
    if r.ReadFile(str(path)) != IFSelect_RetDone:
        raise IOError(f"cannot read {path}")
    r.TransferRoots()
    return r.OneShape()


def faces_of(shape):
    m = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_FACE, m)
    return [TopoDS.Face_s(m.FindKey(i)) for i in range(1, m.Extent() + 1)]


def edges_of(shape):
    m = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_EDGE, m)
    return [TopoDS.Edge_s(m.FindKey(i)) for i in range(1, m.Extent() + 1)]


def _v(p):
    return np.array([p.X(), p.Y(), p.Z()])


def face_info(face):
    s = BRepAdaptor_Surface(face)
    t = TYPE_NAMES.get(s.GetType(), "other")
    p = {}
    if t == "plane":
        pl = s.Plane(); ax = pl.Axis()
        p = {"point": _v(ax.Location()), "normal": _v(ax.Direction())}
    elif t == "cylinder":
        c = s.Cylinder(); ax = c.Axis()
        p = {"point": _v(ax.Location()), "axis": _v(ax.Direction()), "radius": c.Radius()}
    elif t == "cone":
        c = s.Cone(); ax = c.Axis()
        p = {"apex": _v(c.Apex()), "axis": _v(ax.Direction()), "semi_angle": abs(c.SemiAngle())}
    elif t == "sphere":
        c = s.Sphere()
        p = {"center": _v(c.Location()), "radius": c.Radius()}
    elif t == "torus":
        c = s.Torus(); ax = c.Axis()
        p = {"center": _v(ax.Location()), "axis": _v(ax.Direction()),
             "major": c.MajorRadius(), "minor": c.MinorRadius()}
    g = GProp_GProps(); BRepGProp.SurfaceProperties_s(face, g)
    return {"type": t, "params": p, "area": g.Mass()}


def bbox_diag(shape):
    b = Bnd_Box(); BRepBndLib.Add_s(shape, b)
    x0, y0, z0, x1, y1, z1 = b.Get()
    return math.dist((x0, y0, z0), (x1, y1, z1)), np.array([[x0, y0, z0], [x1, y1, z1]])


def tessellate(shape, lin, ang=0.1):
    """Return V (n,3), F (m,3) with outward winding, L (m,) face index."""
    BRepTools.Clean_s(shape)
    BRepMesh_IncrementalMesh(shape, lin, False, ang, True)
    V, F, L = [], [], []
    base = 0
    for fi, f in enumerate(faces_of(shape)):
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(f, loc)
        if tri is None:
            continue
        tr = loc.Transformation()
        n = tri.NbNodes()
        for j in range(1, n + 1):
            q = tri.Node(j).Transformed(tr)
            V.append((q.X(), q.Y(), q.Z()))
        rev = f.Orientation() == TopAbs_REVERSED
        for j in range(1, tri.NbTriangles() + 1):
            t = tri.Triangle(j)
            a, b, c = t.Value(1) - 1 + base, t.Value(2) - 1 + base, t.Value(3) - 1 + base
            F.append((a, c, b) if rev else (a, b, c))
            L.append(fi)
        base += n
    return np.array(V, float).reshape(-1, 3), np.array(F, int).reshape(-1, 3), np.array(L, int)


def edge_polylines(shape, lin, ang=0.1):
    segs = []
    for e in edges_of(shape):
        if BRep_Tool.Degenerated_s(e):
            continue
        try:
            d = GCPnts_TangentialDeflection(BRepAdaptor_Curve(e), ang, lin)
            pts = [_v(d.Value(j)) for j in range(1, d.NbPoints() + 1)]
        except Exception:
            continue
        for p0, p1 in zip(pts[:-1], pts[1:]):
            segs.append(np.concatenate([p0, p1]))
    return np.array(segs).reshape(-1, 6)



def surface_isocurves(shape, lin=.025, ang=.15, density=3, max_faces=500,
                      max_segments=40000, max_edges_per_face=512, time_budget_seconds=5.):
    """Display-only U/V curves clipped by exact face pcurves; never triangulation.

    Intersections divide each parameter line into trim-safe intervals. Face
    classification chooses the interior intervals, including holes and periodic
    seams. Ambiguous trims or exhausted budgets omit optional display curves.
    """
    import time
    from OCP.Adaptor3d import Adaptor3d_IsoCurve
    from OCP.BRepAdaptor import BRepAdaptor_Curve2d
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.Geom2d import Geom2d_Line,Geom2d_TrimmedCurve
    from OCP.Geom2dAPI import Geom2dAPI_InterCurveCurve
    from OCP.GeomAbs import GeomAbs_IsoU,GeomAbs_IsoV
    from OCP.gp import gp_Pnt2d,gp_Dir2d
    from OCP.TopAbs import TopAbs_IN,TopAbs_ON,TopAbs_FORWARD
    faces=faces_of(shape);segs=[];drawn=0;curve_count=0;limitations=set()
    deadline=time.monotonic()+max(0.,time_budget_seconds)
    density=max(1,min(8,int(density)));uv_tol=1e-9
    def in_face(face,u,v):
        return BRepClass_FaceClassifier(face,gp_Pnt2d(float(u),float(v)),uv_tol).State() in (TopAbs_IN,TopAbs_ON)
    for fi,original in enumerate(faces):
        if fi>=max_faces or len(segs)>=max_segments or time.monotonic()>=deadline:
            limitations.add('Display budget reached; remaining CAD faces have no isocurves.')
            break
        before=len(segs)
        try:
            face=TopoDS.Face_s(original.Oriented(TopAbs_FORWARD))
            bounds=np.asarray(BRepTools.UVBounds_s(face),dtype=float)
            if not np.isfinite(bounds).all() or max(abs(bounds))>1e50 or bounds[1]-bounds[0]<=uv_tol or bounds[3]-bounds[2]<=uv_tol:
                limitations.add('Unbounded or singular surface domains were omitted.');continue
            edges=edges_of(face)
            if len(edges)>max_edges_per_face:
                limitations.add('Faces with excessive trim complexity were omitted.');continue
            trims=[]
            for edge in edges:
                if BRep_Tool.Degenerated_s(edge):continue
                adaptor=BRepAdaptor_Curve2d(edge,face);first,last=adaptor.FirstParameter(),adaptor.LastParameter()
                if not math.isfinite(first) or not math.isfinite(last):raise ValueError('Unbounded trim')
                branches=[edge]
                if BRep_Tool.IsClosed_s(edge,face):branches.append(TopoDS.Edge_s(edge.Reversed()))
                for branch in branches:
                    pc=BRep_Tool.CurveOnSurface_s(branch,face,0.,0.)
                    if pc is None:raise ValueError('Missing pcurve')
                    trims.append(Geom2d_TrimmedCurve(pc,first,last))
            if not trims:raise ValueError('No trim boundaries')
            surface=BRepAdaptor_Surface(face)
            for axis in (0,1):
                lower,upper=bounds[2*axis:2*axis+2]
                start,stop=bounds[2*(1-axis):2*(1-axis)+2]
                for fixed in np.linspace(lower,upper,density+2)[1:-1]:
                    if len(segs)>=max_segments or time.monotonic()>=deadline:
                        limitations.add('Display budget reached; remaining CAD isocurves were omitted.');break
                    try:
                        origin=gp_Pnt2d(float(fixed),0.) if axis==0 else gp_Pnt2d(0.,float(fixed))
                        direction=gp_Dir2d(0.,1.) if axis==0 else gp_Dir2d(1.,0.)
                        line=Geom2d_Line(origin,direction);cuts=[float(start),float(stop)]
                        for trim in trims:
                            if time.monotonic()>=deadline:raise TimeoutError('Display budget')
                            intersection=Geom2dAPI_InterCurveCurve(line,trim,uv_tol)
                            if intersection.NbSegments():
                                raise ValueError('Ambiguous trim overlap')
                            for index in range(1,intersection.NbPoints()+1):
                                point=intersection.Point(index);value=point.Y() if axis==0 else point.X()
                                if start-uv_tol<=value<=stop+uv_tol:cuts.append(float(np.clip(value,start,stop)))
                            if len(cuts)>4096:raise ValueError('Excessive trim intersections')
                        cuts=sorted(cuts);unique=[]
                        for value in cuts:
                            if not unique or value-unique[-1]>uv_tol:unique.append(value)
                        line_segments=[];intervals=0
                        for first,last in zip(unique[:-1],unique[1:]):
                            middle=(first+last)/2
                            u,v=(fixed,middle) if axis==0 else (middle,fixed)
                            if last-first<=uv_tol or not in_face(face,u,v):continue
                            curve=Adaptor3d_IsoCurve(surface,GeomAbs_IsoU if axis==0 else GeomAbs_IsoV,float(fixed),float(first),float(last))
                            samples=GCPnts_TangentialDeflection(curve,ang,lin)
                            count=samples.NbPoints()
                            if count>2048 or len(segs)+len(line_segments)+count-1>max_segments:
                                raise ValueError('Curve sampling budget')
                            points=[_v(samples.Value(index)) for index in range(1,count+1)]
                            params=[samples.Parameter(index) for index in range(1,count+1)]
                            if not np.isfinite(points).all():raise ValueError('Non-finite surface samples')
                            interval_start=len(line_segments)
                            for a,b,ta,tb in zip(points[:-1],points[1:],params[:-1],params[1:]):
                                # Redundant classifier checks fail closed if an
                                # intersection algorithm reports an inconsistent interval.
                                for fraction in (0.,.25,.5,.75,1.):
                                    t=ta+(tb-ta)*fraction;u,v=(fixed,t) if axis==0 else (t,fixed)
                                    if not in_face(face,u,v):raise ValueError('Trim interval classification failed')
                                if np.linalg.norm(b-a)>1e-12:line_segments.append(np.concatenate([a,b]))
                            if len(line_segments)>interval_start:intervals+=1
                        if line_segments:
                            segs.extend(line_segments);curve_count+=intervals
                    except Exception:
                        limitations.add('Unsupported, ambiguous or over-budget isocurves were omitted.')
        except Exception:
            limitations.add('Faces with unsupported surface or trim data were omitted.')
        if len(segs)>before:drawn+=1
    skipped=len(faces)-drawn
    status='partial' if limitations or skipped else 'complete'
    if not segs:status='unavailable'
    report={'status':status,'faces_total':len(faces),'faces_drawn':drawn,'faces_skipped':skipped,
            'curve_count':curve_count,'segment_count':len(segs),'limitations':sorted(limitations),
            'linear_deflection_mm':lin,'angular_deflection_rad':ang,'curves_per_parameter_direction':density,
            'max_faces':max_faces,'max_segments':max_segments,'time_budget_seconds':time_budget_seconds,
            'clipping':'Intersections with BRep edge pcurves, then trimmed-face classification',
            'display_only':True}
    return np.asarray(segs,dtype=float).reshape(-1,6),report


def solid_checks(shape):
    def count(kind):
        ex, n = TopExp_Explorer(shape, kind), 0
        while ex.More():
            n += 1; ex.Next()
        return n
    fb = ShapeAnalysis_FreeBounds(shape, 1e-3)
    nfree = 0
    for w in (fb.GetClosedWires(), fb.GetOpenWires()):
        ex = TopExp_Explorer(w, TopAbs_EDGE)
        while ex.More():
            nfree += 1; ex.Next()
    g = GProp_GProps(); BRepGProp.VolumeProperties_s(shape, g, 1e-8)
    valid = BRepCheck_Analyzer(shape,True,True,False).IsValid()
    solids = count(TopAbs_SOLID)
    return {"solids": solids, "shells": count(TopAbs_SHELL), "free_edges": nfree,
            "volume_integration":"adaptive OCCT VolumeProperties, relative epsilon 1e-8",
            "valid": bool(valid), "volume": abs(g.Mass()),
            "closed_solid": bool(solids >= 1 and nfree == 0 and valid)}
