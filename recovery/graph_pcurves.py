"""Exact spatial-XY projection for physical graph parameter curves."""
import numpy as np


def project_graph_pcurves(shape,bound=1e-6):
    from OCP.BRep import BRep_Tool,BRep_Builder
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.Geom import Geom_BSplineCurve,Geom_Line
    from OCP.Geom2d import Geom2d_BSplineCurve
    from OCP.TColgp import TColgp_Array1OfPnt2d
    from OCP.TColStd import TColStd_Array1OfReal,TColStd_Array1OfInteger
    from OCP.gp import gp_Pnt2d
    from .occ_tools import faces_of,edges_of
    builder=BRep_Builder();records=[]
    for fi,face in enumerate(faces_of(shape)):
        surface=BRep_Tool.Surface_s(face);u0,u1,v0,v1=surface.Bounds()
        if not np.isfinite([u0,u1,v0,v1]).all():continue
        affine=True
        for u in np.linspace(u0,u1,3):
            for v in np.linspace(v0,v1,3):
                p=surface.Value(float(u),float(v))
                if abs(p.X()-u)>1e-7 or abs(p.Y()-v)>1e-7:affine=False
        if not affine:continue
        for ei,edge in enumerate(edges_of(face)):
            if BRep_Tool.Degenerated_s(edge):continue
            adaptor=BRepAdaptor_Curve(edge);a,b=adaptor.FirstParameter(),adaptor.LastParameter();curve=BRep_Tool.Curve_s(edge,0.,0.);error=0.
            for t in np.linspace(a,b,65):
                p=adaptor.Value(float(t));error=max(error,p.Distance(surface.Value(p.X(),p.Y())))
            if error>bound:raise ValueError('Spatial edge is outside its physical graph support: '+str(error))
            if isinstance(curve,Geom_BSplineCurve):
                points=TColgp_Array1OfPnt2d(1,curve.NbPoles())
                for i in range(1,curve.NbPoles()+1):p=curve.Pole(i);points.SetValue(i,gp_Pnt2d(p.X(),p.Y()))
                if curve.IsRational():pc=Geom2d_BSplineCurve(points,curve.Weights(),curve.Knots(),curve.Multiplicities(),curve.Degree(),curve.IsPeriodic())
                else:pc=Geom2d_BSplineCurve(points,curve.Knots(),curve.Multiplicities(),curve.Degree(),curve.IsPeriodic())
            elif isinstance(curve,Geom_Line):
                points=TColgp_Array1OfPnt2d(1,2);knots=TColStd_Array1OfReal(1,2);mults=TColStd_Array1OfInteger(1,2)
                for i,t in enumerate([a,b],1):p=adaptor.Value(t);points.SetValue(i,gp_Pnt2d(p.X(),p.Y()));knots.SetValue(i,t);mults.SetValue(i,2)
                pc=Geom2d_BSplineCurve(points,knots,mults,1,False)
            else:continue
            builder.UpdateEdge(edge,pc,face,BRep_Tool.Tolerance_s(edge));builder.Range(edge,face,a,b);builder.SameParameter(edge,True);records.append({'face':fi,'edge_use':ei,'sampled_spatial_support_error_mm':error})
    return {'operation':'exact XY projection of unchanged spatial B-spline/line curves into physical graph parameters','spatial_curves_changed':False,'surfaces_changed':False,'edge_uses':records,'sampled_support_error_bound_mm':bound,'max_sampled_support_error_mm':max((r['sampled_spatial_support_error_mm'] for r in records),default=0.)}
