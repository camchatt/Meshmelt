"""Resolve flagged trim curves simultaneously on both adjacent support surfaces."""
from pathlib import Path
import sys
from collections import defaultdict
import numpy as np
from scipy.interpolate import make_interp_spline
from OCP.BRep import BRep_Builder
from OCP.BRepAdaptor import BRepAdaptor_Surface, BRepAdaptor_Curve2d, BRepAdaptor_Curve
from OCP.BRepCheck import BRepCheck_Analyzer, BRepCheck_NoError
from OCP.Geom import Geom_BSplineCurve
from OCP.Geom2d import Geom2d_BSplineCurve
from OCP.gp import gp_Pnt, gp_Pnt2d, gp_Vec
from OCP.TColgp import TColgp_Array1OfPnt, TColgp_Array1OfPnt2d
from OCP.TColStd import TColStd_Array1OfReal, TColStd_Array1OfInteger
from OCP.TopAbs import TopAbs_FORWARD
from OCP.TopoDS import TopoDS
from OCP.TopTools import TopTools_IndexedMapOfShape
from mesh2cad.brep import write_step
from recovery.occ_tools import read_step,faces_of,edges_of
from recovery.topology_audit import step_audit


def spline(parameters, points):
    interp=make_interp_spline(parameters,points,k=3)
    is3d=points.shape[1]==3
    poles=(TColgp_Array1OfPnt if is3d else TColgp_Array1OfPnt2d)(1,len(interp.c))
    point=gp_Pnt if is3d else gp_Pnt2d
    for i,row in enumerate(interp.c,1):poles.SetValue(i,point(*row))
    values,mults=np.unique(interp.t,return_counts=True)
    knots=TColStd_Array1OfReal(1,len(values))
    multiplicities=TColStd_Array1OfInteger(1,len(values))
    for i,(k,m) in enumerate(zip(values,mults),1):
        knots.SetValue(i,k);multiplicities.SetValue(i,int(m))
    return (Geom_BSplineCurve if is3d else Geom2d_BSplineCurve)(poles,knots,multiplicities,3,False)

def evaluate(surface,params):
    pt=gp_Pnt();du=gp_Vec();dv=gp_Vec()
    surface.D1(*params,pt,du,dv)
    return np.array(pt.Coord()),np.array([du.Coord(),dv.Coord()]).T

def align(edge,faces,count):
    curve=BRepAdaptor_Curve(edge)
    surfaces=[BRepAdaptor_Surface(face,False) for face in faces]
    trims=[BRepAdaptor_Curve2d(edge,face) for face in faces]
    parameters=np.linspace(curve.FirstParameter(),curve.LastParameter(),count)
    points=[]; coords=[]; max_move=0.; max_gap=0.
    for t in parameters:
        pt=gp_Pnt();tangent=gp_Vec()
        curve.D1(t,pt,tangent)
        ref=np.array(pt.Coord());direction=np.array(tangent.Normalized().Coord())
        uv=np.array([c.Value(t).Coord() for c in trims])
        for it in range(6):
            (pa,ja),(pb,jb)=[evaluate(s,u) for s,u in zip(surfaces,uv)]
            error=np.r_[pa-pb,(pa-ref)@direction]
            if np.max(abs(error))<2e-11:break
            jac=np.vstack([np.column_stack([ja,-jb]),np.r_[direction@ja,0.,0.]])
            uv-=np.linalg.lstsq(jac,error,rcond=1e-11)[0].reshape(2,2)
        p=(pa+pb)*.5
        points.append(p);coords.append(uv)
        max_gap=max(max_gap,np.linalg.norm(pa-pb))
        max_move=max(max_move,np.linalg.norm(p-ref))
    if max_move>3e-4 or max_gap>1e-7:
        return False
    coords=np.array(coords)
    builder=BRep_Builder()
    builder.UpdateEdge(edge,spline(parameters,np.array(points)),1e-7)
    for i,face in enumerate(faces):
        builder.UpdateEdge(edge,spline(parameters,coords[:,i,:]),face,1e-7)
    builder.SameRange(edge,True);builder.SameParameter(edge,True)
    return True



# Shared edge diagnostics from Meshmelt resolve_pass_edges.py.
def check(model):
    analyzer=BRepCheck_Analyzer(model,True,True,True)
    edge_map=TopTools_IndexedMapOfShape();owners=defaultdict(list);bad={}
    for face in faces_of(model):
        valid=analyzer.IsValid(face)
        for edge in edges_of(face):
            key=edge_map.Add(TopoDS.Edge_s(edge.Oriented(TopAbs_FORWARD)))
            owners[key].append(face)
            if valid:continue
            result=analyzer.Result(edge)
            if result.IsStatusOnShape(face) and any(s!=BRepCheck_NoError for s in result.StatusOnShape(face)):
                bad[key]=face
    return edge_map,owners,bad


def verified_step(path):
    # Keep the original STEP unchanged. Try alternate sampling on a fresh read.
    original=read_step(path)
    if BRepCheck_Analyzer(original,True,False,True).IsValid():
        return path,0
    for count in (65,129,33,97):
        model=read_step(path)
        edge_map,owners,bad=check(model)
        if not bad:
            break
        fixed=0
        for key in bad:
            pair=owners[key]
            if len(pair)!=2 or pair[0].IsSame(pair[1]):
                continue
            fixed+=int(align(TopoDS.Edge_s(edge_map.FindKey(key)),pair,count))
        if fixed!=len(bad):
            continue
        trial=path.with_name('shared_'+str(count)+'.step')
        if write_step(model,str(trial),tolerance=1.e-7):
            audit=step_audit(trial)
            if audit['exact_curve_on_surface_valid'] and audit['brep_valid']:
                return trial,fixed
    raise ValueError('Could not resolve the shared trims after STEP exchange')
