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
