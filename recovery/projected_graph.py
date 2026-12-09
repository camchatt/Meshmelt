"""Projected-UV adapter for graph-like solid patches; existing LS spline fitter.

Supports a simple polygonal supporting base and a single-valued top. Rejects
holes, undercuts, overhangs and ambiguous projection; no fixture dimensions.
"""
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from mesh2cad.freeform import fit_bspline,to_occ,_boundary_loops,_is_disk,MARGIN


def build(mesh,fit_target):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeFace,BRepBuilderAPI_Sewing,BRepBuilderAPI_MakeSolid
    from OCP.Geom2d import Geom2d_Line,Geom2d_TrimmedCurve
    from OCP.Geom import Geom_Plane
    from OCP.gp import gp_Pnt2d,gp_Dir2d,gp_Pnt,gp_Dir,gp_Pln
    from OCP.BRepLib import BRepLib
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepTools import BRepTools_WireExplorer
    from OCP.GeomProjLib import GeomProjLib
    from OCP.BRepFill import BRepFill
    from OCP.TopoDS import TopoDS
    from .occ_tools import solid_checks
    if not mesh.is_watertight or not mesh.is_winding_consistent:raise ValueError('Projected graph requires closed oriented source')
    v=np.asarray(mesh.vertices);f=np.asarray(mesh.faces);span=float(np.linalg.norm(np.ptp(v,axis=0)));eps=max(span*1e-5,1e-6)
    adj=mesh.face_adjacency;flat=adj[mesh.face_adjacency_angles<5e-4];g=coo_matrix((np.ones(len(flat)),(flat[:,0],flat[:,1])),shape=(len(f),len(f)));_,labels=connected_components(g,directed=False);areas=np.bincount(labels,weights=mesh.area_faces)
    chosen=None
    for label in np.argsort(areas)[::-1][:12]:
        ids=np.flatnonzero(labels==label);pts=v[np.unique(f[ids])];origin=pts.mean(0);normal=-np.sum(mesh.face_normals[ids]*mesh.area_faces[ids,None],axis=0);normal/=np.linalg.norm(normal);heights=(v-origin)@normal
        if np.max(abs((pts-origin)@normal))>eps or min(heights)<-eps:continue
        base=np.all(abs(heights[f])<eps,axis=1);loops=_boundary_loops(f[base])
        if len(loops)!=1:continue
        chosen=(origin,normal,heights,base,loops[0]);break
    if chosen is None:raise ValueError('No unambiguous single-loop supporting planar base')
    origin,normal,heights,base,loop=chosen;boundary=v[loop]-origin;_,_,axes=np.linalg.svd(boundary,full_matrices=False);x=axes[0]-normal*np.dot(axes[0],normal);x/=np.linalg.norm(x);y=np.cross(normal,x);frame=np.array([x,y,normal]).T;local=(v-origin)@frame;polygon=local[loop,:2]
    # Remove collinear samples; retain real footprint corners and cap complexity.
    keep=list(range(len(loop)));changed=True
    while changed and len(keep)>3:
        changed=False
        for k in range(len(keep)):
            a,b,c=polygon[keep[k-1]],polygon[keep[k]],polygon[keep[(k+1)%len(keep)]];edge=c-a
            if abs(edge[0]*(b-a)[1]-edge[1]*(b-a)[0])/max(np.linalg.norm(edge),1e-15)<eps:
                keep.pop(k);changed=True;break
    polygon=polygon[keep]
    if not 3<=len(polygon)<=64:raise ValueError('Projected footprint has unsupported complexity')
    area=.5*float(np.sum(polygon[:,0]*np.roll(polygon[:,1],-1)-polygon[:,1]*np.roll(polygon[:,0],-1)))
    if area<0:polygon=polygon[::-1];area=-area
    dot=mesh.face_normals@normal;top=(dot>.05)&~base
    if np.any((dot<-.05)&~base) or not _is_disk(f[top]):raise ValueError('Overhang, underside or non-disk graph patch')
    other=~(top|base)
    if np.any(abs(dot[other])>.02):raise ValueError('Source sidewalls are not parallel to the derived projection direction')
    projected_area=float(np.sum(mesh.area_faces[top]*dot[top]))
    if abs(projected_area-area)>max(area*.001,eps):raise ValueError('Projected top does not cover the simple footprint once')
    top_loops=_boundary_loops(f[top])
    if len(top_loops)!=1:raise ValueError('Ambiguous graph boundary')
    lo=polygon.min(0);extent=np.ptp(polygon,axis=0)
    if min(extent)<eps:raise ValueError('Degenerate projected footprint')
    uv=MARGIN+(1-2*MARGIN)*(local[:,:2]-lo)/extent
    fitted=fit_bspline(v,f[top],min(.02,fit_target*.2),max_ctrl=20,give_up=fit_target*5,uv_override=uv)
    if fitted is None or fitted[1]>fit_target:raise ValueError('Existing bicubic LS fitter could not fit projected graph within target')
    primitive,error=fitted;surface=to_occ(primitive);poly_uv=MARGIN+(1-2*MARGIN)*(polygon-lo)/extent;maker=BRepBuilderAPI_MakeWire()
    for a,b in zip(poly_uv,np.roll(poly_uv,-1,axis=0)):
        delta=b-a;length=float(np.linalg.norm(delta));curve=Geom2d_TrimmedCurve(Geom2d_Line(gp_Pnt2d(*a),gp_Dir2d(*delta)),0.,length);edge=BRepBuilderAPI_MakeEdge(curve,surface).Edge();BRepLib.BuildCurves3d_s(edge,1e-8);maker.Add(edge)
    if not maker.IsDone():raise ValueError('Exact projected top wire did not connect')
    top_wire=maker.Wire();top_face=BRepBuilderAPI_MakeFace(surface,top_wire,True).Face();plane=Geom_Plane(gp_Pln(gp_Pnt(*origin),gp_Dir(*normal)));bottom_maker=BRepBuilderAPI_MakeWire();edges=[];explorer=BRepTools_WireExplorer(top_wire)
    while explorer.More():edges.append(explorer.Current());explorer.Next()
    bottoms=[]
    for edge in edges:
        adaptor=BRepAdaptor_Curve(edge);curve=BRep_Tool.Curve_s(edge,0.,0.);projected=GeomProjLib.ProjectOnPlane_s(curve,plane,gp_Dir(*normal),True);bottom=BRepBuilderAPI_MakeEdge(projected,adaptor.FirstParameter(),adaptor.LastParameter()).Edge();bottoms.append(bottom);bottom_maker.Add(bottom)
    if not bottom_maker.IsDone():raise ValueError('Projected base wire did not connect')
    base_face=BRepBuilderAPI_MakeFace(plane,bottom_maker.Wire(),True).Face();base_face.Reverse();sides=[BRepFill.Face_s(a,b) for a,b in zip(edges,bottoms)]
    sew=BRepBuilderAPI_Sewing(1e-7,True,True,True,False)
    for face in [top_face,base_face]+sides:sew.Add(face)
    sew.Perform();sewed=sew.SewedShape();shell=TopoDS.Shell_s(sewed);solid=BRepBuilderAPI_MakeSolid(shell).Solid();BRepLib.OrientClosedSolid_s(solid)
    checks=solid_checks(solid)
    if not checks['closed_solid'] or checks['solids']!=1:raise ValueError('Projected graph closure is not one valid closed solid')
    bnd=np.array(top_loops[0]);motion=np.linalg.norm(primitive.eval(uv[bnd])-v[bnd],axis=1);samples=primitive.eval(uv[np.unique(f[top])]);xy_error=float(np.max(np.linalg.norm(((samples-origin)@frame)[:,:2]-local[np.unique(f[top]),:2],axis=1)))
    report={'method':'Source-derived planar projection UV adapter to existing MIT regularized bicubic LS fitter; exact surface-trim boundaries and ruled closure','top_source_triangles':int(top.sum()),'top_source_area_pct':100*float(mesh.area_faces[top].sum())/mesh.area,'ruled_wall_source_area_pct':100*float(mesh.area_faces[other].sum())/mesh.area,'base_plane_source_area_pct':100*float(mesh.area_faces[base].sum())/mesh.area,'footprint_corners':len(polygon),'projection_origin_mm':origin.tolist(),'projection_normal':normal.tolist(),'projected_area_mm2':projected_area,'base_footprint_area_mm2':area,'fit_vertex_and_chord_error_mm':error,'boundary_motion_max_mm':float(max(motion)),'boundary_motion_rms_mm':float(np.sqrt(np.mean(motion**2))),'projection_xy_fit_error_mm':xy_error,'bspline_poles':list(primitive.ctrl.shape[:2]),'sidewall_policy':'Exact ruled walls joining fitted cap boundary to source-derived base plane; intentional shoulder/corner creases','no_overhang_guard':True,'source_mesh_modified':False}
    return solid,report
