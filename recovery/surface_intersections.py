"""Bounded OCCT surface/surface intersection refinement on unchanged supports.

Reuses OCCT GeomInt_IntSS joint spatial/parameter curve generation. This is
numerical trim reconstruction, not source-surface fitting or tolerance relaxation.
"""
import numpy as np


def refine(shape,movement_bound=1e-4,consistency_bound=1e-6):
    from OCP.BRep import BRep_Tool,BRep_Builder
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomProjLib import GeomProjLib
    from OCP.GeomInt import GeomInt_IntSS
    from OCP.GeomAPI import GeomAPI_ProjectPointOnCurve
    from OCP.TopExp import TopExp
    from .occ_tools import faces_of,edges_of
    from .curve_consistency import curve_consistency
    faces=faces_of(shape);face_edges=[edges_of(f) for f in faces];builder=BRep_Builder();initial=curve_consistency(shape);projected=[]
    # First remove pure parameterization error without moving spatial curves.
    for row in initial['edge_uses']:
        if row['max_distance_mm']<=consistency_bound*.25:continue
        fi,ei=row['face'],row['edge_use'];face=faces[fi];edge=face_edges[fi][ei]
        if BRep_Tool.IsClosed_s(edge,face):continue
        c=BRepAdaptor_Curve(edge);a,b=c.FirstParameter(),c.LastParameter();pc=GeomProjLib.Curve2d_s(BRep_Tool.Curve_s(edge,0.,0.),a,b,BRep_Tool.Surface_s(face),1e-10)
        if pc is None:continue
        builder.UpdateEdge(edge,pc,face,BRep_Tool.Tolerance_s(edge));builder.Range(edge,face,a,b);projected.append([fi,ei])
    audit=curve_consistency(shape);targets=[]
    for row in audit['edge_uses']:
        if row['max_distance_mm']<=1e-7:continue
        edge=face_edges[row['face']][row['edge_use']]
        if not any(edge.IsSame(e) for e in targets):targets.append(edge)
    records=[];cache={}
    for edge in targets:
        users=[i for i,es in enumerate(face_edges) if any(edge.IsSame(e) for e in es)]
        if len(users)!=2:raise ValueError('Trim refinement requires exactly two incident faces')
        fi,fj=users;sa,sb=[BRep_Tool.Surface_s(faces[i]) for i in users];key=tuple(users)
        if key not in cache:
            op=GeomInt_IntSS(sa,sb,1e-10,True,True,True)
            if not op.IsDone() or op.NbLines()==0:raise ValueError('OCCT did not resolve shared support intersection')
            cache[key]=op
        op=cache[key];old=BRepAdaptor_Curve(edge);ta,tb=old.FirstParameter(),old.LastParameter();old_points=[old.Value(t) for t in [ta,(ta+tb)/2,tb]];choices=[]
        for i in range(1,op.NbLines()+1):
            if not op.HasLineOnS1(i) or not op.HasLineOnS2(i):continue
            c=op.Line(i);projections=[GeomAPI_ProjectPointOnCurve(p,c) for p in old_points]
            if any(p.NbPoints()==0 for p in projections):continue
            choices.append((max(p.LowerDistance() for p in projections),i,projections[0].LowerDistanceParameter(),projections[-1].LowerDistanceParameter()))
        if not choices:raise ValueError('No joint spatial/parameter intersection matches the shared trim')
        distance,i,a,b=min(choices)
        if distance>movement_bound:raise ValueError('Shared trim reconstruction exceeds bounded numerical movement: '+str((users,distance)))
        c=op.Line(i).Copy();pa=op.LineOnS1(i).Copy();pb=op.LineOnS2(i).Copy()
        if a>b:
            a,b=c.ReversedParameter(a),c.ReversedParameter(b);c.Reverse();pa.Reverse();pb.Reverse()
        c,pa,pb=_polish_joint(sa,sb,pa,pb,a,b)
        maximum=0.;motion=0.
        for t in np.linspace(a,b,513):
            p=c.Value(float(t));ua=pa.Value(float(t));ub=pb.Value(float(t));maximum=max(maximum,p.Distance(sa.Value(ua.X(),ua.Y())),p.Distance(sb.Value(ub.X(),ub.Y())))
        for t in np.linspace(ta,tb,65):
            projection=GeomAPI_ProjectPointOnCurve(old.Value(float(t)),c,a,b)
            if projection.NbPoints()==0:raise ValueError('Refined trim lost an existing edge segment')
            motion=max(motion,projection.LowerDistance())
        if maximum>consistency_bound or motion>movement_bound:raise ValueError('Joint support trim failed geometric bounds: '+str((users,maximum,motion,a,b)))
        tolerance=max(BRep_Tool.Tolerance_s(edge),maximum*1.1+1e-9)
        endpoints=[old_points[0],old_points[-1]];vertices=[TopExp.FirstVertex_s(edge),TopExp.LastVertex_s(edge)];assign=[]
        for vertex in vertices:
            p=BRep_Tool.Pnt_s(vertex);which=int(p.Distance(endpoints[1])<p.Distance(endpoints[0]));parameter=a if which==0 else b;point=c.Value(parameter);move=p.Distance(point)
            if move>movement_bound:raise ValueError('Trim endpoint movement exceeded numerical bound')
            assign.append((vertex,parameter,point,move))
        builder.UpdateEdge(edge,c,tolerance);builder.UpdateEdge(edge,pa,faces[fi],tolerance);builder.UpdateEdge(edge,pb,faces[fj],tolerance);builder.Range(edge,a,b)
        for face in [faces[fi],faces[fj]]:builder.Range(edge,face,a,b)
        builder.SameRange(edge,True);builder.SameParameter(edge,True)
        for vertex,parameter,point,move in assign:
            vt=max(BRep_Tool.Tolerance_s(vertex),move*1.1+1e-9);builder.UpdateVertex(vertex,point,vt);builder.UpdateVertex(vertex,float(parameter),edge,vt)
            for face in [faces[fi],faces[fj]]:builder.UpdateVertex(vertex,float(parameter),edge,face,vt)
        records.append({'faces':users,'sampled_support_error_mm':maximum,'max_spatial_curve_movement_mm':motion,'max_vertex_movement_mm':max(item[3] for item in assign),'spatial_curve_poles':c.NbPoles() if hasattr(c,'NbPoles') else None})
    final=curve_consistency(shape,annotate=True)
    if not final['within_numerical_bound']:raise ValueError('Refined shared trims still exceed strict numerical consistency: '+str(final['max_distance_mm']))
    return {'method':'OCCT GeomInt_IntSS joint curve and two pcurves; unchanged supports','surfaces_changed':False,'initial_max_curve_error_mm':initial['max_distance_mm'],'projected_pcurves':projected,'movement_bound_mm':movement_bound,'consistency_bound_mm':consistency_bound,'intersections':records,'final_max_curve_error_mm':final['max_distance_mm']}



def _fit_curve(parameters,points):
    """Reuse the joint-trim spline compression used by section_intersections."""
    from scipy.interpolate import splprep,BSpline
    from OCP.Geom import Geom_BSplineCurve
    from OCP.Geom2d import Geom2d_BSplineCurve
    from OCP.TColgp import TColgp_Array1OfPnt,TColgp_Array1OfPnt2d
    from OCP.TColStd import TColStd_Array1OfReal,TColStd_Array1OfInteger
    from OCP.gp import gp_Pnt,gp_Pnt2d
    fit,_=splprep(np.asarray(points).T,u=parameters,s=1e-16,k=3);spline=BSpline(fit[0],np.array(fit[1]).T,fit[2]);knots,mults=np.unique(spline.t,return_counts=True);kk=TColStd_Array1OfReal(1,len(knots));mm=TColStd_Array1OfInteger(1,len(knots))
    for i,(k,m) in enumerate(zip(knots,mults)):kk.SetValue(i+1,float(k));mm.SetValue(i+1,int(m))
    dim=spline.c.shape[1];poles=(TColgp_Array1OfPnt if dim==3 else TColgp_Array1OfPnt2d)(1,len(spline.c))
    for i,p in enumerate(spline.c):poles.SetValue(i+1,(gp_Pnt if dim==3 else gp_Pnt2d)(*map(float,p)))
    return (Geom_BSplineCurve if dim==3 else Geom2d_BSplineCurve)(poles,kk,mm,3,False)


def _polish_joint(sa,sb,pa,pb,a,b):
    """Newton-polish OCCT intersection UV pairs, fixing one curve coordinate."""
    from OCP.gp import gp_Pnt,gp_Vec
    probe=np.array([[pa.Value(float(t)).X(),pa.Value(float(t)).Y()] for t in np.linspace(a,b,17)]);fixed=int(np.argmax(np.ptp(probe,axis=0)));variable=1-fixed;ts=np.linspace(a,b,2049);xyz=[];uva=[];uvb=[]
    def evaluate(surface,u,v):
        p=gp_Pnt();du=gp_Vec();dv=gp_Vec();surface.D1(float(u),float(v),p,du,dv)
        return np.array([p.X(),p.Y(),p.Z()]),np.array([[du.X(),du.Y(),du.Z()],[dv.X(),dv.Y(),dv.Z()]])
    for t in ts:
        qa=pa.Value(float(t));qb=pb.Value(float(t));uv=np.array([qa.X(),qa.Y(),qb.X(),qb.Y()])
        for _ in range(12):
            p,da=evaluate(sa,*uv[:2]);q,db=evaluate(sb,*uv[2:]);error=p-q
            if np.linalg.norm(error)<1e-12:break
            jac=np.column_stack([da[variable],-db[0],-db[1]]);delta=np.linalg.lstsq(jac,-error,rcond=1e-13)[0];uv[[variable,2,3]]+=delta
        else:raise ValueError('Joint intersection parameter polishing did not converge')
        xyz.append((p+q)/2);uva.append(uv[:2].copy());uvb.append(uv[2:].copy())
    return _fit_curve(ts,xyz),_fit_curve(ts,uva),_fit_curve(ts,uvb)



