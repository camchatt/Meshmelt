"""Refine Boolean cylinder/section intersections jointly on both supports."""
import numpy as np
from scipy.interpolate import BSpline,splprep
from scipy.optimize import brentq

def refine(shape,long_axis=0,bound=1e-4):
    from .occ_tools import faces_of,edges_of
    from OCP.BRep import BRep_Tool,BRep_Builder
    from OCP.BRepAdaptor import BRepAdaptor_Surface,BRepAdaptor_Curve,BRepAdaptor_Curve2d
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Cylinder,GeomAbs_BSplineSurface
    from OCP.Geom import Geom_BSplineCurve
    from OCP.Geom2d import Geom2d_BSplineCurve
    from OCP.TColgp import TColgp_Array1OfPnt,TColgp_Array1OfPnt2d
    from OCP.TColStd import TColStd_Array1OfReal,TColStd_Array1OfInteger
    from OCP.gp import gp_Pnt,gp_Pnt2d
    from OCP.TopExp import TopExp
    faces=faces_of(shape);edges=edges_of(shape);users=[[f for f in faces if any(e.IsSame(q) for q in edges_of(f))] for e in edges]
    builder=BRep_Builder();records=[]
    def xyz(p):return np.array([p.X(),p.Y(),p.Z()])
    def curve(t,points):
        fit,_=splprep(np.asarray(points).T,u=t,s=1e-16,k=3);spline=BSpline(fit[0],np.array(fit[1]).T,fit[2]);knots,mults=np.unique(spline.t,return_counts=True);kk=TColStd_Array1OfReal(1,len(knots));mm=TColStd_Array1OfInteger(1,len(knots))
        for i,(k,m) in enumerate(zip(knots,mults)):kk.SetValue(i+1,float(k));mm.SetValue(i+1,int(m))
        dim=spline.c.shape[1];poles=(TColgp_Array1OfPnt if dim==3 else TColgp_Array1OfPnt2d)(1,len(spline.c))
        for i,p in enumerate(spline.c):poles.SetValue(i+1,(gp_Pnt if dim==3 else gp_Pnt2d)(*map(float,p)))
        return (Geom_BSplineCurve if dim==3 else Geom2d_BSplineCurve)(poles,kk,mm,3,False)
    for edge,fs in zip(edges,users):
        if len(fs)!=2:continue
        types=[BRepAdaptor_Surface(f).GetType() for f in fs]
        if GeomAbs_Cylinder not in types or GeomAbs_BSplineSurface not in types:continue
        cylinder_face=fs[types.index(GeomAbs_Cylinder)];spline_face=fs[types.index(GeomAbs_BSplineSurface)]
        cylinder=BRepAdaptor_Surface(cylinder_face).Cylinder();origin=xyz(cylinder.Location());direction=xyz(cylinder.Axis().Direction());cs=BRep_Tool.Surface_s(cylinder_face);ss=BRep_Tool.Surface_s(spline_face)
        pc=BRepAdaptor_Curve2d(edge,cylinder_face);old=BRepAdaptor_Curve(edge);u0,u1,v0,v1=BRepTools.UVBounds_s(spline_face)
        transverse=next(i for i in range(3) if i!=long_axis and abs(direction[i])<.5)
        ts=np.linspace(old.FirstParameter(),old.LastParameter(),2049);points=[];uvs=[];cuvs=[];motion=[]
        for t in ts:
            theta=pc.Value(float(t)).X();xy=xyz(cs.Value(theta,0.));u=float(xy[long_axis]);wanted=xy[transverse]
            def residual(v):return xyz(ss.Value(u,float(v)))[transverse]-wanted
            a,b=residual(v0),residual(v1)
            if a*b>0:
                v=v0 if abs(a)<abs(b) else v1
                if min(abs(a),abs(b))>bound:raise ValueError('Intersection leaves spline support')
            else:v=brentq(residual,v0,v1,xtol=1e-14)
            point=xyz(ss.Value(u,v));z=float(np.dot(point-origin,direction));points.append(point);uvs.append([u,v]);cuvs.append([theta,z]);motion.append(np.linalg.norm(point-xyz(old.Value(float(t)))))
        if max(motion)>bound:raise ValueError('Intersection refinement exceeds numerical geometry movement bound')
        c3=curve(ts,points);c2s=curve(ts,uvs);c2c=curve(ts,cuvs)
        builder.UpdateEdge(edge,c3,1e-7);builder.UpdateEdge(edge,c2s,spline_face,1e-7);builder.UpdateEdge(edge,c2c,cylinder_face,1e-7)
        builder.Range(edge,float(ts[0]),float(ts[-1]));builder.Range(edge,spline_face,float(ts[0]),float(ts[-1]));builder.Range(edge,cylinder_face,float(ts[0]),float(ts[-1]));builder.SameParameter(edge,True);builder.SameRange(edge,True)
        for vertex,point in [(TopExp.FirstVertex_s(edge),points[0]),(TopExp.LastVertex_s(edge),points[-1])]:
            displacement=float(np.linalg.norm(point-xyz(BRep_Tool.Pnt_s(vertex))))
            builder.UpdateVertex(vertex,gp_Pnt(*point),max(BRep_Tool.Tolerance_s(vertex),displacement*1.1+1e-7))
        records.append({'samples':len(ts),'spatial_curve_poles':c3.NbPoles(),'spline_pcurve_poles':c2s.NbPoles(),'cylinder_pcurve_poles':c2c.NbPoles(),'max_curve_movement_mm':float(max(motion))})
    return {'operation':'joint numerical refinement of cylinder/spline intersection spatial curves and both pcurves; supports unchanged','numerical_movement_bound_mm':bound,'edges':records,'max_curve_movement_mm':max((r['max_curve_movement_mm'] for r in records),default=0.)}


