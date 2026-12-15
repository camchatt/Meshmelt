"""Source-derived section reconstruction for elongated two-layer solids.

The adapter reuses scipy tensor splines and OCCT exact support segmentation.
It is deliberately narrow: two separated section families, a round connecting
post and optional round transverse bore. Admission and fit evidence are retained;
unsupported topology is declined rather than filled by an outer envelope.
"""
import numpy as np
import trimesh
from scipy.interpolate import make_interp_spline


def _crossings(poly, axis, value):
    result=[]
    for a,b in zip(poly[:-1],poly[1:]):
        if (a[axis]-value)*(b[axis]-value)<=0 and abs(b[axis]-a[axis])>1e-12:
            result.append(a+(b-a)*((value-a[axis])/(b[axis]-a[axis])))
    return np.asarray(result)


def _fill_bore_section(profiles):
    """Fill only the admitted bore gap, preserving both original outer contours."""
    from .semantic_rims import clipped_outer_arc
    if len(profiles)!=2:raise ValueError('Bore precursor requires two separated material contours')
    left,right=sorted((np.asarray(p) for p in profiles),key=lambda p:np.mean(p[:,1]));arcs=[]
    if left[:,1].max()>=right[:,1].min():raise ValueError('Bore contours are not transversely separated')
    for p,side in [(left,0),(right,1)]:
        a=p[:-1];b=p[1:];dy=abs(b[:,1]-a[:,1]);dz=abs(b[:,2]-a[:,2]);width=np.ptp(p[:,1]);height=np.ptp(p[:,2]);middle=(a[:,1]+b[:,1])/2
        near=middle>p[:,1].max()-width*.25 if side==0 else middle<p[:,1].min()+width*.25
        wall=(dz>dy)&near&(dz>height*1e-8)
        if not wall.any():raise ValueError('No source-supported inner bore wall in section')
        values=np.r_[a[wall,1],b[wall,1]];epsilon=max(width,height)*1e-7
        cut=float(values.min()-epsilon if side==0 else values.max()+epsilon)
        arcs.append(clipped_outer_arc(p,cut,side))
    # Each arc runs from its original upper cap to its original lower cap.
    # Only the two links across the known hole are synthetic precursor edges.
    l,r=arcs;loop=np.vstack([l[0],r,l[::-1],l[0]])
    keep=np.r_[True,np.linalg.norm(np.diff(loop,axis=0),axis=1)>1e-12];loop=loop[keep]
    if np.linalg.norm(loop[-1]-loop[0])>1e-12:loop=np.vstack([loop,loop[0]])
    return loop


def periodic_section(poly,count=192):
    """Consistent seam at the lower mid-width crossing, not a noisy minimum."""
    p=np.asarray(poly[:-1]);yz=p[:,1:]
    if np.sum(yz[:,0]*np.roll(yz[:,1],-1)-yz[:,1]*np.roll(yz[:,0],-1))<0:p=p[::-1]
    mid=(p[:,1].min()+p[:,1].max())/2;hits=[]
    for i in range(len(p)):
        q,r=p[i],p[(i+1)%len(p)]
        if (q[1]-mid)*(r[1]-mid)<=0 and abs(r[1]-q[1])>1e-12:
            hit=q+(r-q)*((mid-q[1])/(r[1]-q[1]));hits.append((hit[2],i,hit))
    if not hits:raise ValueError('Section has no stable lower seam')
    _,i,hit=min(hits,key=lambda row:row[0]);p=np.vstack([hit,p[i+1:],p[:i+1],hit])
    length=np.r_[0,np.cumsum(np.linalg.norm(np.diff(p,axis=0),axis=1))]
    if length[-1]<1e-6:raise ValueError('Degenerate section')
    u=np.linspace(0,length[-1],count,endpoint=False)
    points=np.column_stack([np.interp(u,length,p[:,i]) for i in range(3)])
    return np.vstack([points,points[0]])


def _circle(points,target):
    p=np.asarray(points,float)
    if len(p)<8:raise ValueError('Insufficient round-feature evidence')
    origin=p.mean(0);q=p-origin
    c=np.linalg.lstsq(np.column_stack([2*q,np.ones(len(q))]),(q*q).sum(1),rcond=None)[0]
    radius=float(np.sqrt(c[2]+sum(c[:2]**2)));center=c[:2]+origin
    error=np.abs(np.linalg.norm(p-center,axis=1)-radius)
    initial_max=float(max(error));minimax_used=False
    # A least-squares circle optimizes average error, while CAD fit targets bound
    # the worst discrepancy. Refine the same analytic primitive deterministically.
    from scipy.optimize import minimize
    def constraints(v):
        residual=np.linalg.norm(q-v[:2],axis=1)-v[2]
        return np.r_[v[3]-residual,v[3]+residual]
    result=minimize(lambda v:v[3],np.r_[center-origin,radius,initial_max],method='SLSQP',
                    bounds=[(None,None),(None,None),(max(1e-9,target),None),(0.,None)],
                    constraints=[{'type':'ineq','fun':constraints}],options={'ftol':1e-12,'maxiter':300})
    if result.success and np.isfinite(result.x).all():
        candidate_center=result.x[:2]+origin;candidate_radius=float(result.x[2])
        candidate_error=np.abs(np.linalg.norm(p-candidate_center,axis=1)-candidate_radius)
        if max(candidate_error)<=initial_max+1e-9:
            center,radius,error=candidate_center,candidate_radius,candidate_error;minimax_used=True
    if radius<=target or max(error)>max(.3,3*target):raise ValueError('Section feature is not sufficiently circular')
    return center,radius,{'samples':len(p),'center_local_mm':center.tolist(),'radius_mm':radius,'max_radial_residual_mm':float(max(error)),'rms_radial_residual_mm':float(np.sqrt(np.mean(error**2))),'fit_objective':'minimax radial residual' if minimax_used else 'least-squares fallback','initial_least_squares_max_mm':initial_max,'minimax_refinement_used':minimax_used}


def _solid(stations,profiles,world_axes,count):
    from mesh2cad.freeform import BSplineSurf,to_occ
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeFace,BRepBuilderAPI_Sewing,BRepBuilderAPI_MakeSolid
    from OCP.BRepLib import BRepLib
    from OCP.TopoDS import TopoDS
    from .occ_tools import solid_checks
    data=np.array([periodic_section(p,count)[:,world_axes] for p in profiles])
    b=make_interp_spline(np.linspace(0,1,data.shape[1]),data,axis=1,bc_type='periodic')
    a=make_interp_spline(stations,np.moveaxis(b.c,0,1),axis=0)
    surface=to_occ(BSplineSurf(a.c,a.t,b.t,3))
    sew=BRepBuilderAPI_Sewing(1e-6)
    breaks=np.linspace(stations[0],stations[-1],max(3,int(np.ceil((stations[-1]-stations[0])/20))+1))
    for u0,u1 in zip(breaks[:-1],breaks[1:]):
        for v0,v1 in zip([0,.25,.5,.75],[.25,.5,.75,1.]):
            patch=surface.Copy();patch.Segment(float(u0),float(u1),v0,v1)
            sew.Add(BRepBuilderAPI_MakeFace(patch,1e-7).Face())
    for u in [stations[0],stations[-1]]:
        wire=BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(surface.UIso(float(u))).Edge()).Wire()
        sew.Add(BRepBuilderAPI_MakeFace(wire,True).Face())
    sew.Perform();shape=BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(sew.SewedShape())).Solid();BRepLib.OrientClosedSolid_s(shape)
    checks=solid_checks(shape)
    if not checks['closed_solid'] or checks['solids']!=1:raise ValueError('Section family did not form one valid closed solid')
    return shape,{'stations':len(stations),'station_range_mm':[float(stations[0]),float(stations[-1])],'cross_section_samples':count,'tensor_poles':list(a.c.shape[:2]),'native_spline_patches':4*(len(breaks)-1),'kernel_checks':checks}


def build(mesh,target,progress=None,prepare_only=False):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse,BRepAlgoAPI_Cut
    from OCP.gp import gp_Pnt,gp_Dir,gp_Ax2
    from .occ_tools import solid_checks
    emit=progress or (lambda *args:None)
    if not mesh.is_watertight or not mesh.is_winding_consistent or len(mesh.split())!=1:raise ValueError('Layered sections require one closed oriented source component')
    ext=np.ptp(mesh.vertices,axis=0);axes=np.argsort(ext)[::-1];world=np.argsort(axes)
    if ext[axes[0]]<4*ext[axes[1]] or ext[axes[1]]<2*ext[axes[2]]:raise ValueError('Source is not an elongated layered section candidate')
    local=trimesh.Trimesh(np.asarray(mesh.vertices)[:,axes],mesh.faces,process=False)
    lo,hi=local.bounds;span=hi-lo;epsilon=min(.005,target*.05);cache={}
    def sections(x):
        key=round(float(x),9)
        if key not in cache:
            section=local.section([1,0,0],[float(x),0,0])
            cache[key]=[] if section is None else sorted(section.discrete,key=lambda p:p[:,2].mean())
        return cache[key]
    scan=np.linspace(lo[0]+epsilon,hi[0]-epsilon,257)
    rows=[sections(x) for x in scan]
    pairs=[(x,p) for x,p in zip(scan,rows) if len(p)==2 and p[1][:,2].min()>p[0][:,2].max()+target]
    if len(pairs)<len(scan)*.4:raise ValueError('No dominant pair of separated source section families')
    thickness=float(np.median([np.ptp(p[0][:,2]) for _,p in pairs]))
    if thickness<=0 or thickness>span[2]*.3:raise ValueError('Layer sections lack a thin lower support')
    def kind(x):
        p=sections(x)
        if len(p)==2 and p[1][:,2].min()>p[0][:,2].max()+target:return 'pair'
        if len(p)==1:return 'bridge' if np.ptp(p[0][:,2])>thickness*2.5 else 'base'
        if len(p)==2 and max(q[:,2].max() for q in p)-min(q[:,2].min() for q in p)<thickness*2:return 'bore'
        return 'unsupported'
    kinds=[kind(x) for x in scan]
    if 'unsupported' in kinds:raise ValueError('Unrecognized source section topology')
    active=[i for i,k in enumerate(kinds) if k in ('pair','bridge')]
    if not active or active[0]==0 or active[-1]==len(scan)-1:raise ValueError('Upper layer must terminate within the lower layer span')
    bridge=[i for i,k in enumerate(kinds) if k=='bridge']
    if not bridge or bridge!=list(range(bridge[0],bridge[-1]+1)):raise ValueError('Exactly one connecting section interval is required')
    bore=[i for i,k in enumerate(kinds) if k=='bore']
    if bore and bore!=list(range(bore[0],bore[-1]+1)):raise ValueError('At most one round lower-layer bore is supported')
    def boundary(a,b,predicate):
        side=predicate(a)
        for _ in range(16):
            mid=(a+b)/2
            if predicate(mid)==side:a=mid
            else:b=mid
        return (a+b)/2
    upper_lo=boundary(scan[active[0]-1],scan[active[0]],lambda x:kind(x) in ('pair','bridge'))
    upper_hi=boundary(scan[active[-1]],scan[active[-1]+1],lambda x:kind(x) in ('pair','bridge'))
    post_lo=boundary(scan[bridge[0]-1],scan[bridge[0]],lambda x:kind(x)=='bridge')
    post_hi=boundary(scan[bridge[-1]],scan[bridge[-1]+1],lambda x:kind(x)=='bridge')
    emit('layered_sections','Fitting two measured section families and their source-derived round connection')
    def stations(a,b):
        # Dense end stations avoid cubic overshoot where section width collapses.
        step=min(2.,max(.25,(b-a)/220));end=min(8.,(b-a)*.1)
        return np.unique(np.r_[a+epsilon,np.arange(a+.2,a+end,.2),np.arange(a+end,b-end,step),np.arange(b-end,b-.1,.2),b-epsilon])
    lower_x=[];lower_p=[];upper_x=[];upper_p=[]
    for x in stations(lo[0],hi[0]):
        k=kind(x);p=sections(x)
        if k=='bridge':continue
        if k=='bore':
            profile=_fill_bore_section(p)
        elif k in ('base','pair'):profile=p[0]
        else:raise ValueError('Unrecognized refined lower section')
        lower_x.append(x);lower_p.append(profile)
    for x in stations(upper_lo,upper_hi):
        if kind(x)=='pair':upper_x.append(x);upper_p.append(sections(x)[1])
        elif kind(x)!='bridge':raise ValueError('Unrecognized refined upper section')
    # Recover the post circle from actual contour intersections in the layer gap.
    before=max((x,p) for x,p in pairs if x<post_lo)
    after=min((x,p) for x,p in pairs if x>post_hi)
    post_points=[];post_bottom=[];post_top=[]
    for x in np.linspace(post_lo+epsilon,post_hi-epsilon,31):
        weight=(x-before[0])/(after[0]-before[0])
        bottom=(1-weight)*before[1][0][:,2].max()+weight*after[1][0][:,2].max()
        top=(1-weight)*before[1][1][:,2].min()+weight*after[1][1][:,2].min()
        hits=_crossings(sections(x)[0],2,(bottom+top)/2)
        if len(hits)!=2:raise ValueError('Connecting region is not a single round post')
        post_points.extend(hits[:,:2]);post_bottom.append(bottom);post_top.append(top)
    center,radius,post_report=_circle(post_points,target)
    bore_report=None
    if bore:
        hole_lo=boundary(scan[bore[0]-1],scan[bore[0]],lambda x:kind(x)=='bore')
        hole_hi=boundary(scan[bore[-1]],scan[bore[-1]+1],lambda x:kind(x)=='bore')
        points=[]
        for x in np.linspace(hole_lo+epsilon,hole_hi-epsilon,31):
            ps=sorted(sections(x),key=lambda p:p[:,1].mean())
            if len(ps)!=2:raise ValueError('Ambiguous bore section')
            points.extend([[x,ps[0][:,1].max()],[x,ps[1][:,1].min()]])
        hole_center,hole_radius,bore_report=_circle(points,target)
    if prepare_only:
        return {'lower_x':np.array(lower_x),'lower_profiles':lower_p,'upper_x':np.array(upper_x),'upper_profiles':upper_p,'axes':axes,'world':world,'local_mesh':local,'post_center':center,'post_radius':radius,'post_z':(min(post_bottom)-thickness*.5,max(post_top)+thickness*.5),'post_report':post_report,'bore_center':hole_center if bore else None,'bore_radius':hole_radius if bore else None,'bore_report':bore_report,'bounds':np.array([lo,hi])}
    emit("layered_base", "Constructing lower section support")
    base,base_report=_solid(lower_x,lower_p,world,256)
    emit("layered_upper", "Constructing upper section support")
    grip,grip_report=_solid(upper_x,upper_p,world,192)
    def cylinder(c,r,z0,z1):
        p=np.array([c[0],c[1],z0])[world];direction=np.array([0.,0.,1.])[world]
        return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*p),gp_Dir(*direction)),r,float(z1-z0)).Shape()
    emit("layered_join", "Joining measured layers and restoring bore")
    post=cylinder(center,radius,min(post_bottom)-thickness*.5,max(post_top)+thickness*.5)
    shape=base
    for tool in [post,grip]:
        op=BRepAlgoAPI_Fuse(shape,tool);op.SetRunParallel(True);op.Build();shape=op.Shape()
    if bore:
        tool=cylinder(hole_center,hole_radius,lo[2]-span[2],hi[2]+span[2]);op=BRepAlgoAPI_Cut(shape,tool);op.SetRunParallel(True);op.Build();shape=op.Shape()
    emit('layered_intersections','Refining shared intersection curves on unchanged spline and cylinder supports')
    from .section_intersections import refine
    intersections=refine(shape,long_axis=int(axes[0]),bound=min(1e-4,target*.001))
    checks=solid_checks(shape)
    if not checks['closed_solid'] or checks['solids']!=1:raise ValueError('Layer reconstruction did not retain one valid closed solid')
    report={'method':'source-derived two-layer section families, periodic bicubic tensor interpolation, exact shared support segmentation, measured round post and bore','local_axis_order':axes.tolist(),'base':base_report,'upper':grip_report,'post':post_report,'bore':bore_report,'kernel_checks':checks,'intersection_refinement':intersections,'source_triangles':len(mesh.faces),'source_mesh_modified':False,'faces_fallback':0,'unresolved_faces':0,'unresolved_area_pct':0.,'builder_fallback_source_area_pct':0.,'retained_facet_source_union_area_pct':0.,'bspline_source_area_pct':None,'analytic_source_area_pct':None,'general_freeform_enabled':True,'limitations':['Admission is limited to elongated two-layer bodies with one round post and at most one round bore.','Spline fit and round-feature approximation require independent full-source deviation validation.','No original CAD feature history is inferred.']}
    return shape,report

