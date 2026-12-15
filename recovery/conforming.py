"""Experimental source-conforming recovery for coupled analytic carriers.

Reuse: vendored MIT mesh2cad fitting/intersections, OCCT analytic geometry, and
Meshmelt radial_stitch. This module never consumes reference CAD, cached files,
source names, or model-specific dimensions. A job-local segmentation may be
reused only after its source digest and requested tolerance are checked.
"""
from __future__ import annotations
from dataclasses import dataclass
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
import copy,hashlib,json,time
import numpy as np
from mesh2cad.fit import Cylinder,Cone,perp_basis,_circle2d
from mesh2cad.segment import Region
from mesh2cad.freeform import _boundary_loops
from .conforming_surfaces import analytic_patch,conical_ring


class UnsupportedConforming(RuntimeError):
    """A bounded strategy decline, not an input-admission decision."""
    def __init__(self,message,carriers=()):
        super().__init__(message);self.carriers=tuple(carriers)


@dataclass(frozen=True)
class Budgets:
    target: float
    vertex_fit: float
    carrier: float
    ordinary_fit: float
    motion: float
    edge: float = 1e-7

    @classmethod
    def from_target(cls,tolerance):
        t=float(tolerance)
        if not np.isfinite(t) or t<=0:raise ValueError('tolerance must be finite and positive')
        if t<1e-5:raise UnsupportedConforming('Requested tolerance is below this strategy numerical allocation')
        return cls(t,.3*t,.85*t,.3*t,.85*t)


def samples(mesh,triangles,dense=False):
    triangles=np.asarray(mesh.triangles)[triangles]
    if dense:
        weights=np.array([(a/8,b/8,1-(a+b)/8) for a in range(9) for b in range(9-a)])
        return np.einsum('ki,tij->tkj',weights,triangles).reshape(-1,3)
    return np.concatenate([triangles.reshape(-1,3),((triangles+np.roll(triangles,1,axis=1))/2).reshape(-1,3),triangles.mean(1)])


def boundary_pairs(mesh,region):
    return {tuple(sorted((int(a),int(b)))) for loop in _boundary_loops(mesh.faces[region.tris]) for a,b in zip(loop,np.roll(loop,-1))}


def radial_interval(triangles,origin,axis):
    """Continuous radial extrema over closed planar source triangles.

    The maximum of a convex norm is at a vertex. The minimum is on an edge,
    unless the projected triangle contains the axis. No sampling certificate.
    """
    triangles=np.asarray(triangles,float);axis=np.asarray(axis,float)
    if triangles.ndim!=3 or triangles.shape[1:]!=(3,3) or not np.isfinite(triangles).all():raise ValueError('Finite source triangles required')
    if not np.isfinite(axis).all() or abs(np.linalg.norm(axis)-1)>1e-10:raise ValueError('Unit cylinder axis required')
    rel=triangles-np.asarray(origin);rad=rel-(rel@axis)[...,None]*axis
    high=float(np.linalg.norm(rad,axis=2).max());low=float('inf')
    for j in range(3):
        a=rad[:,j];d=rad[:,(j+1)%3]-a
        t=np.clip(-np.einsum('ij,ij->i',a,d)/np.maximum(np.einsum('ij,ij->i',d,d),1e-30),0,1)
        low=min(low,float(np.linalg.norm(a+t[:,None]*d,axis=1).min()))
    x,y=perp_basis(axis);uv=np.stack([rad@x,rad@y],-1)
    cross=np.array([uv[:,j,0]*uv[:,(j+1)%3,1]-uv[:,j,1]*uv[:,(j+1)%3,0] for j in range(3)]).T
    nondegenerate=np.abs(cross.sum(1))>1e-20*max(1.,high*high)
    if (nondegenerate&(np.all(cross>=0,1)|np.all(cross<=0,1))).any():low=0.
    return low,high


def feasible_radius(nominal,low,high,budget):
    values=np.asarray([nominal,low,high,budget],float)
    if not np.isfinite(values).all() or budget<=0 or low<0 or high<low or nominal<=0:raise ValueError('Invalid finite radius allocation')
    lower,upper=high-budget,low+budget
    if lower>upper or upper<=0:raise UnsupportedConforming('Source chord radial range exceeds carrier allocation')
    radius=float(np.clip(nominal,max(lower,np.finfo(float).eps),upper))
    return radius,{'continuous_radial_interval_mm':[low,high],'feasible_radius_interval_mm':[lower,upper],
                   'nominal_vertex_fit_radius_mm':nominal,'radius_mm':radius,'continuous_carrier_max_mm':max(abs(radius-low),abs(high-radius))}


def _standalone_boundary_supported(mesh,region):
    """Match existing patch builders' periodic trim domain before selection.

    A bounded patch has one nonwinding loop. The existing annulus builder
    requires two winding loops, optionally with nonwinding source holes.
    Unsupported domains remain source patches; they are not omitted.
    """
    loops=_boundary_loops(mesh.faces[region.tris])
    if not loops:return False
    x,y=perp_basis(region.prim.a);windings=[]
    for ids in loops:
        relative=mesh.vertices[ids]-region.prim.o
        angles=np.arctan2(relative@y,relative@x)
        windings.append(float(np.angle(np.exp(1j*(np.roll(angles,-1)-angles))).sum()))
    if len(loops)==1:return abs(windings[0])<=1e-6
    return (sum(abs(abs(w)-2*np.pi)<=1e-6 for w in windings)==2
            and all(abs(w)<=1e-6 or abs(abs(w)-2*np.pi)<=1e-6 for w in windings))


def discover_carriers(mesh,regions,budgets):
    """Bounded parallel source supports, with exact coupling where adjacent."""
    planes=[r for r in regions if r.kind=='plane' and len(r.tris)>=2]
    seeds=sorted([r for r in regions if r.kind=='cylinder' and len(r.tris)>=6],key=lambda r:-float(mesh.area_faces[r.tris].sum()))
    if not planes or not seeds:raise UnsupportedConforming('No supported planar/cylindrical carrier family')
    # A broad planar support establishes an intrinsic axis, never world Z.
    planes.sort(key=lambda r:-float(mesh.area_faces[r.tris].sum()))
    axes=[]
    for r in planes[:32]:
        a=np.asarray(r.prim.n);a=a/np.linalg.norm(a)
        if not any(abs(a@b)>1-1e-8 for b in axes):axes.append(a)
    scores=[sum(float(mesh.area_faces[r.tris].sum()) for r in seeds if abs(r.prim.a@a)>1-1e-5) for a in axes]
    if not scores or max(scores)<=0:raise UnsupportedConforming('No unambiguous parallel support axis')
    axis=axes[int(np.argmax(scores))];x,y=perp_basis(axis)
    adjacency=[[] for _ in mesh.faces]
    for a,b in mesh.face_adjacency:adjacency[a].append(int(b));adjacency[b].append(int(a))
    triangles=np.asarray(mesh.triangles);centers=np.asarray(mesh.triangles_center);normals=np.asarray(mesh.face_normals)
    recovered=[];covered=np.zeros(len(mesh.faces),bool);reports=[]
    for seed in seeds[:64]:
        if abs(seed.prim.a@axis)<1-1e-5 or covered[seed.tris].all():continue
        if float(mesh.area_faces[seed.tris].sum())<.0003*mesh.area:continue
        primitive=Cylinder(seed.prim.o,axis,seed.prim.R);anchor=int(seed.tris[np.argmax(mesh.area_faces[seed.tris])])
        try:
            for _ in range(3):
                error=np.abs(primitive.dist(triangles.reshape(-1,3))).reshape(-1,3).max(1)
                agreement=np.abs(np.einsum('ij,ij->i',primitive.normal(centers),normals))
                eligible=(error<=budgets.vertex_fit)&(agreement>=np.cos(np.deg2rad(5)))
                if not eligible[anchor]:raise UnsupportedConforming('Seed does not support fixed-axis reconstruction')
                seen={anchor};queue=[anchor]
                for triangle in queue:
                    for nb in adjacency[triangle]:
                        if nb not in seen and eligible[nb]:seen.add(nb);queue.append(nb)
                ids=np.array(sorted(seen));points=mesh.vertices[np.unique(mesh.faces[ids])]
                centered=np.c_[points@x,points@y];singular=np.linalg.svd(centered-centered.mean(0),compute_uv=False)
                if len(ids)<6 or singular[-1]/max(singular[0],1e-30)<1e-4:raise UnsupportedConforming('Cylinder arc is ill-conditioned')
                cx,cy,radius=_circle2d(points@x,points@y);primitive=Cylinder(cx*x+cy*y,axis,radius)
            if np.any(covered[ids]) or np.max(abs(primitive.dist(points)))>budgets.vertex_fit:continue
            low,high=radial_interval(triangles[ids],primitive.o,axis)
            primitive.R,evidence=feasible_radius(primitive.R,low,high,budgets.carrier)
            region=Region('cylinder',primitive,set(),seed.sign);region.tris=ids
            recovered.append(region);covered[ids]=True;reports.append(evidence|{'source_triangles':len(ids),'source_area_mm2':float(mesh.area_faces[ids].sum())})
        except (ValueError,RuntimeError,np.linalg.LinAlgError):continue
    if not recovered:raise UnsupportedConforming('No source-supported cylinder within continuous carrier budget')
    order=sorted(range(len(recovered)),key=lambda i:-float(mesh.area_faces[recovered[i].tris].sum()))
    anchor=recovered[order[0]];outer=boundary_pairs(mesh,anchor)
    chosen=[order[0]]+[i for i in order[1:] if outer&boundary_pairs(mesh,recovered[i])]
    if len(chosen)<2:
        # Disjoint bore/wall cylinders need no mutual intersection curve. Keep
        # the existing coupled selection unchanged whenever it is available.
        chosen=[i for i in order if _standalone_boundary_supported(mesh,recovered[i])]
        if not chosen:raise UnsupportedConforming('No supported standalone cylindrical trim domain')
    carriers=[recovered[i] for i in chosen];details=[reports[i] for i in chosen]
    for region in regions:
        if region.kind!='cone' or not outer&boundary_pairs(mesh,region):continue
        direction=axis*(1 if region.prim.a@axis>=0 else -1);origin=np.array(anchor.prim.o)
        points=mesh.vertices[np.unique(mesh.faces[region.tris])];z=(points-origin)@direction;rho=np.linalg.norm((points-origin)-z[:,None]*direction,axis=1)
        k,b=np.linalg.lstsq(np.c_[z,np.ones(len(z))],rho,rcond=None)[0]
        if k<=0:continue
        primitive=Cone(origin,direction,-b/k,np.arctan(k));error=float(np.max(abs(primitive.dist(samples(mesh,region.tris,True)))))
        if not np.isfinite(error) or error>budgets.ordinary_fit:continue
        candidate=copy.deepcopy(region);candidate.prim=primitive;carriers.append(candidate)
        details.append({'source_triangles':len(region.tris),'source_area_mm2':float(mesh.area_faces[region.tris].sum()),'dense_carrier_max_mm':error,'kind':'cone'})
    if len(carriers)>32:raise UnsupportedConforming('Strategy resource limit: more than 32 coupled carriers')
    return carriers,details,axis


def coupled_faces(mesh,carriers,regions,budgets):
    """Shared source-indexed vertices/edges on exact analytic intersections."""
    from OCP.Geom import Geom_CylindricalSurface,Geom_ConicalSurface,Geom_Circle
    from OCP.Geom2d import Geom2d_Line
    from OCP.gp import gp_Ax3,gp_Ax2,gp_Pnt,gp_Dir,gp_Pnt2d,gp_Dir2d
    from OCP.GeomAPI import GeomAPI_ProjectPointOnCurve
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex,BRepBuilderAPI_MakeEdge
    from OCP.BRep import BRep_Builder,BRep_Tool
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    from OCP.TopExp import TopExp
    from mesh2cad.intersections import _intersection_branches
    working=mesh.copy();surfaces=[];sets=[];axis=carriers[0].prim.a;plane_at={}
    for region in regions:
        if region.kind!='plane' or len(region.tris)<2 or abs(region.prim.n@axis)<1-1e-8:continue
        for vertex in np.unique(mesh.faces[region.tris]):plane_at.setdefault(int(vertex),[]).append(region.prim)
    for region in carriers:
        primitive=region.prim;x,y=perp_basis(primitive.a);origin=primitive.apex if region.kind=='cone' else primitive.o
        ax=gp_Ax3(gp_Pnt(*origin),gp_Dir(*primitive.a),gp_Dir(*x))
        surfaces.append(Geom_ConicalSurface(ax,primitive.alpha,0.) if region.kind=='cone' else Geom_CylindricalSurface(ax,primitive.R));sets.append(boundary_pairs(mesh,region))
    pairs=[];constraints={};vertices={};positions={};shared={};builder=BRep_Builder();joint_report=[]
    for i in range(len(carriers)):
        for j in range(i+1,len(carriers)):
            common=sets[i]&sets[j]
            if common:pairs.append((i,j,common))
            for edge in common:
                for vertex in edge:constraints.setdefault(vertex,set()).update((i,j))
    if sum(len(edges) for _,_,edges in pairs)>4000:raise UnsupportedConforming('Strategy resource limit: shared intersection edge count')
    for vertex,ids in constraints.items():
        primitives=[carriers[i].prim for i in ids]+plane_at.get(vertex,[]);point=np.array(mesh.vertices[vertex],copy=True)
        for _ in range(20):
            residual=np.array([p.dist(point[None])[0] for p in primitives]);jacobian=np.array([p.normal(point[None])[0] for p in primitives]);point-=np.linalg.lstsq(jacobian,residual,rcond=None)[0]
            if max(abs(residual))<1e-11:break
        residual=max(abs(p.dist(point[None])[0]) for p in primitives)
        if not np.isfinite(point).all() or residual>budgets.edge*.1 or np.linalg.norm(point-mesh.vertices[vertex])>budgets.motion:raise UnsupportedConforming('Incompatible shared support vertex',ids)
        positions[vertex]=point;vertices[vertex]=BRepBuilderAPI_MakeVertex(gp_Pnt(*point)).Vertex()
    for i,j,common in pairs:
        branches=_intersection_branches(surfaces[i],surfaces[j])
        # Exact positive-nappe coaxial circle; unbounded intersection can return
        # the unused opposite nappe. Both supports and source branch stay checked.
        if carriers[i].kind=='cylinder' and carriers[j].kind=='cone':
            cylinder,cone=carriers[i].prim,carriers[j].prim;offset=cone.apex-cylinder.o
            if abs(abs(cylinder.a@cone.a)-1)<1e-12 and np.linalg.norm(offset-(offset@cylinder.a)*cylinder.a)<budgets.edge:
                center=cone.apex+cone.a*cylinder.R/np.tan(cone.alpha);x,y=perp_basis(cylinder.a)
                circle=Geom_Circle(gp_Ax2(gp_Pnt(*center),gp_Dir(*cylinder.a),gp_Dir(*x)),cylinder.R);pcs=[]
                for region in (carriers[i],carriers[j]):
                    p=region.prim;px,py=perp_basis(p.a);q=np.array(circle.Value(0.).Coord())-(p.apex if region.kind=='cone' else p.o)
                    u=float(np.arctan2(q@py,q@px));v=float(q@p.a) if region.kind=='cylinder' else cylinder.R/np.sin(p.alpha)
                    pcs.append(Geom2d_Line(gp_Pnt2d(u,v),gp_Dir2d(float(cylinder.a@p.a),0.)))
                branches=[SimpleNamespace(Curve=lambda c=circle:c,FirstCurve2d=lambda p=pcs[0]:p,SecondCurve2d=lambda p=pcs[1]:p)]
        for a,b in sorted(common):
            choices=[]
            for branch in branches:
                curve=branch.Curve();projections=[GeomAPI_ProjectPointOnCurve(gp_Pnt(*positions[v]),curve) for v in (a,b)]
                if all(p.NbPoints() for p in projections):choices.append((max(p.LowerDistance() for p in projections),branch,projections))
            if not choices:raise UnsupportedConforming('No shared support intersection',(i,j))
            if sum(item[0]<=budgets.edge for item in choices)>1:raise UnsupportedConforming('Ambiguous matching support intersection branches',(i,j))
            gap,branch,projections=min(choices,key=lambda item:item[0]);curve=branch.Curve();parameters=[p.LowerDistanceParameter() for p in projections]
            if gap>budgets.edge:raise UnsupportedConforming(f'Intersection misses exact shared vertex: gap {gap:.9g} mm',(i,j))
            if curve.IsPeriodic() and abs(parameters[1]-parameters[0])>curve.Period()/2:
                parameters[int(parameters[0]>=parameters[1])]+=curve.Period()
            if parameters[0]<parameters[1]:edge=BRepBuilderAPI_MakeEdge(curve,vertices[a],vertices[b],*parameters).Edge()
            else:edge=TopoDS.Edge_s(BRepBuilderAPI_MakeEdge(curve,vertices[b],vertices[a],parameters[1],parameters[0]).Edge().Reversed())
            maximum=0.
            for region,surface,pc in zip((carriers[i],carriers[j]),(surfaces[i],surfaces[j]),(branch.FirstCurve2d(),branch.SecondCurve2d())):
                p=region.prim
                if pc is None:
                    if region.kind!='cylinder':raise UnsupportedConforming('Kernel intersection has no conical pcurve')
                    x,y=perp_basis(p.a);q=np.array(curve.Value(0.).Coord())-p.o;dq=np.array(curve.Value(1.).Coord())-p.o-q;dv=float(dq@p.a)
                    if abs(abs(dv)-1)>1e-9:raise UnsupportedConforming('Missing non-axial intersection pcurve')
                    pc=Geom2d_Line(gp_Pnt2d(float(np.arctan2(q@y,q@x)),float(q@p.a)),gp_Dir2d(0.,dv))
                for parameter in np.linspace(min(parameters),max(parameters),65):
                    point=curve.Value(float(parameter));uv=pc.Value(float(parameter));maximum=max(maximum,point.Distance(surface.Value(uv.X(),uv.Y())),abs(float(p.dist(np.array(point.Coord())[None])[0])))
                if maximum>budgets.edge:raise UnsupportedConforming(f'Actual intersection support/pcurve inconsistency: {maximum:.9g} mm',(i,j))
                builder.UpdateEdge(edge,pc,surface,TopLoc_Location(),budgets.edge)
            if BRep_Tool.Tolerance_s(edge)>budgets.edge:raise UnsupportedConforming('Kernel edge enlarged numerical tolerance')
            shared[(a,b)]=(edge,a,b);joint_report.append({'carrier_pair':[i,j],'source_vertices':[a,b],'physical_support_max_mm':maximum})
    for vertex,point in positions.items():working.vertices[vertex]=point
    patches=[];records=dict(shared);candidate=np.array(working.vertices,copy=True)
    for region,surface in zip(carriers,surfaces):
        helper=conical_ring if len(_boundary_loops(mesh.faces[region.tris]))>1 else analytic_patch
        face,edges,coords,_=helper(working,region,budgets.motion,records,vertices,surface);patches.append(face)
        for edge,a,b in edges:
            records[tuple(sorted((a,b)))]=(edge,a,b);vertices[a]=TopExp.FirstVertex_s(edge,True);vertices[b]=TopExp.LastVertex_s(edge,True);candidate[a]=coords[a];candidate[b]=coords[b]
    if np.linalg.norm(candidate-mesh.vertices,axis=1).max()>budgets.motion:raise UnsupportedConforming('Total coupled boundary motion exceeds allocation')
    return patches,records,vertices,candidate,joint_report


def construction_region_count(regions):
    """Charge the existing resource cap only for patches construction attempts.

    Singleton source facets remain in the immutable source and are retained by
    stitching; they do not trigger analytic patch construction below.
    """
    return sum(r.kind in ('plane','cylinder','cone','sphere','torus') and len(r.tris)>=2 for r in regions)


def build_candidate(mesh,regions,tolerance,progress=None):
    from OCP.TopExp import TopExp
    from OCP.BRepCheck import BRepCheck_Analyzer
    from .radial_stitch import stitch
    emit=progress or (lambda stage,message:None);budgets=Budgets.from_target(tolerance)
    attempted_regions=construction_region_count(regions)
    if len(mesh.faces)>150000 or attempted_regions>12000:raise UnsupportedConforming('Strategy resource limit; source remains eligible for other reconstruction methods')
    if not mesh.is_watertight or not mesh.is_winding_consistent or len(mesh.split(only_watertight=False))!=1:raise UnsupportedConforming('Strategy requires one consistently oriented closed source shell; cavities/multibody unsupported')
    before=hashlib.sha256(mesh.vertices.tobytes()+mesh.faces.tobytes()).hexdigest();start=time.perf_counter()
    carriers,details,axis=discover_carriers(mesh,regions,budgets);emit('conforming','Recovering source-supported coupled analytic carriers')
    declined_carriers=[]
    for attempt in range(min(16,len(carriers))):
        try:
            patches,boundary,vertices,positions,joints=coupled_faces(mesh,carriers,regions,budgets);break
        except UnsupportedConforming as exc:
            removable=[i for i in exc.carriers if i!=0 and carriers[i].kind=='cylinder']
            if not removable:raise
            index=min(removable,key=lambda i:float(mesh.area_faces[carriers[i].tris].sum()))
            declined_carriers.append({'kind':carriers[index].kind,'source_area_mm2':float(mesh.area_faces[carriers[index].tris].sum()),'reason':str(exc),'disposition':'source-preserved fallback patches; feature not omitted'})
            del carriers[index];del details[index]
            if sum(r.kind=='cylinder' for r in carriers)<2:raise UnsupportedConforming('No supported coupled cylinder pair remains')
    else:raise UnsupportedConforming('Strategy resource limit: bounded carrier compatibility attempts exhausted')
    replaced=np.zeros(len(mesh.faces),bool)
    for region in carriers:replaced[region.tris]=True
    coupled={i for joint in joints for i in joint['carrier_pair']}
    accepted=[{'kind':r.kind,'source_triangles':len(r.tris),'source_area_mm2':float(mesh.area_faces[r.tris].sum()),'method':'coupled_analytic_intersection' if i in coupled else 'independent_source_qualified_support'} for i,r in enumerate(carriers)];rejected=[]
    normals=np.cross(mesh.triangles[:,1]-mesh.triangles[:,0],mesh.triangles[:,2]-mesh.triangles[:,0]);areas=np.array([mesh.area_faces[r.tris].sum() for r in regions]);order=sorted(range(len(regions)),key=lambda i:(regions[i].kind=='plane',-areas[i]))
    for index in order:
        region=regions[index]
        if region.kind not in ('plane','cylinder','cone','sphere','torus') or len(region.tris)<2 or np.any(replaced[region.tris]):continue
        try:
            error=float(np.max(abs(region.prim.dist(samples(mesh,region.tris)))))
            if not np.isfinite(error) or error>budgets.ordinary_fit:raise UnsupportedConforming('Source samples exceed ordinary carrier allocation')
            face,records,candidate,info=analytic_patch(mesh,region,budgets.motion,boundary if region.kind=='plane' else None,vertices if region.kind=='plane' else None)
            ids=np.unique([v for _,a,b in records for v in (a,b)])
            if region.kind!='plane':
                if any(tuple(sorted((a,b))) in boundary for _,a,b in records):raise UnsupportedConforming('Additional nonplanar boundary requires coupling')
                if any(int(v) in vertices and np.linalg.norm(candidate[v]-positions[v])>budgets.edge for v in ids):raise UnsupportedConforming('Additional support vertex incompatible')
            trial=positions.copy();trial[ids]=candidate[ids];newmask=replaced.copy();newmask[region.tris]=True
            affected=np.unique(mesh.vertex_faces[ids].ravel());affected=affected[(affected>=0)&(~newmask[np.maximum(affected,0)])];q=trial[mesh.faces[affected]];newnorm=np.cross(q[:,1]-q[:,0],q[:,2]-q[:,0])
            if np.any(np.einsum('ij,ij->i',normals[affected],newnorm)<=0):raise UnsupportedConforming('Boundary motion would invert retained source feature')
            patches.append(face);replaced=newmask;positions=trial
            for edge,a,b in records:
                key=tuple(sorted((a,b)))
                if key not in boundary:boundary[key]=(edge,a,b)
                vertices[a]=TopExp.FirstVertex_s(edge,True);vertices[b]=TopExp.LastVertex_s(edge,True)
            accepted.append({'kind':region.kind,'source_triangles':len(region.tris),'source_area_mm2':float(areas[index]),'method':'analytic_source_projection','sample_support_max_mm':error})
        except (ValueError,RuntimeError) as exc:rejected.append({'kind':region.kind,'source_area_mm2':float(areas[index]),'reason':str(exc)})
    recovered=float(mesh.area_faces[replaced].sum());curved=sum(r['source_area_mm2'] for r in accepted if r['kind']!='plane')
    if curved<.01*mesh.area:raise UnsupportedConforming('Insufficient genuine analytic carrier area; not a curved-triangle wrapper')
    transition=[i for i,tri in enumerate(mesh.faces) if not replaced[i] and any(tuple(sorted((int(tri[j]),int(tri[(j+1)%3])))) in boundary for j in range(3))]
    emit('conforming','Sewing shared analytic carriers and source-conforming boundary bands')
    solid,stitch_report=stitch(patches,list(boundary.values()),np.asarray(mesh.vertices),np.asarray(mesh.faces),replaced,budgets.motion)
    if not BRepCheck_Analyzer(solid.wrapped,True,True,True).IsValid():raise UnsupportedConforming('Native candidate fails exact BRep validation')
    if hashlib.sha256(mesh.vertices.tobytes()+mesh.faces.tobytes()).hexdigest()!=before:raise RuntimeError('Source arrays changed during conforming construction')
    report={'strategy':'experimental_source_conforming','experimental':True,
        'resource_accounting':{'total_segmented_regions':len(regions),'processable_regions':attempted_regions,'processable_region_cap':12000,'source_triangle_cap':150000,'ignored_metadata_regions_remain_source_patches':len(regions)-attempted_regions},'budgets_mm':vars(budgets),'selected_surface_counts':dict(Counter(r['kind'] for r in accepted)),
        'selected_region_count':len(accepted),'source_recovered_area_pct':100*recovered/mesh.area,'source_recovered_curved_area_pct':100*curved/mesh.area,
        'source_recovered_planar_area_pct':100*(recovered-curved)/mesh.area,'source_transition_area_pct':100*float(mesh.area_faces[transition].sum())/mesh.area,
        'source_unchanged_facet_area_pct':100*(mesh.area-recovered-float(mesh.area_faces[transition].sum()))/mesh.area,
        'source_triangles_replaced':int(replaced.sum()),'source_triangles_retained':int((~replaced).sum()),'source_arrays_unchanged':True,'native_exact_valid':True,
        'carrier_fits':details,'declined_carriers':declined_carriers,'shared_intersections':joints,'accepted_regions':accepted,'rejected_regions':rejected,'stitch':stitch_report,'construction_seconds':time.perf_counter()-start,
        'not_an_all_analytic_reconstruction':True,'limits':'Mixed analytic carriers, explicit transition surfaces and source facets; no original feature history or external CAD-reader certification.'}
    return solid.wrapped,report


def recover_conforming(source,output,tolerance,samples_count,progress=None,runtime=None,context=None):
    from .validation import validate,digest
    from .topology_audit import stl_audit,step_audit
    from mesh2cad.brep import write_step
    source=Path(source);output=Path(output);before=digest(source);start=time.perf_counter();output.parent.mkdir(parents=True,exist_ok=True)
    if not context or context.get('source_sha256')!=before or context.get('tolerance')!=float(tolerance) or not context.get('generic'):
        raise UnsupportedConforming('No matching job-local generic segmentation; independent strategy declined')
    shape,report=build_candidate(context['mesh'],context['regions'],tolerance,progress)
    from .portable_trims import finite_periodic_trims
    shape,report['portable_trims']=finite_periodic_trims(shape)
    if not write_step(shape,output,tolerance=1e-7):raise RuntimeError('Conforming STEP export failed')
    raw_path=output.with_suffix('.construction.json');raw_path.write_text(json.dumps(report,indent=2,default=str))
    # Release producer geometry before the independent serialized STEP import.
    # Validation still reads the emitted bytes and populates runtime from that read.
    import gc
    del shape
    gc.collect()
    upstream={'faces_fallback':report['source_triangles_retained'],'unresolved_faces':report['source_triangles_retained'],
        'unresolved_area_pct':100-report['source_recovered_area_pct'],'preserved_source_patch_union_area_pct':100-report['source_recovered_area_pct']}
    roundtrip=[];validation_timings={}
    quality=validate(source,output,tolerance,samples_count,upstream=upstream,shape_observer=roundtrip.append,timings=validation_timings)
    quality['validation_timings_seconds']=validation_timings
    quality['raw_strategy_acceptance']=quality['acceptance'].copy()
    audit={'mesh':stl_audit(source),'step':step_audit(output,shape=roundtrip[0])};topo=audit['step'];mesh_topo=audit['mesh']['exact_coordinate_weld']
    acceptance=quality['acceptance'];acceptance.pop('zero_builder_fallback',None)
    acceptance.update(manifold_step_topology=topo['free_boundary_edges']==0 and topo['nonmanifold_or_invalid_edge_uses']==0,
        exact_curve_on_surface_valid=topo['exact_curve_on_surface_valid'],manifold_source_topology=mesh_topo['boundary_edges']==0 and mesh_topo['nonmanifold_edges']==0 and mesh_topo['nonmanifold_vertex_links']==0,
        source_immutable=digest(source)==before,genuine_analytic_carriers=bool(report['source_recovered_curved_area_pct']>=1.))
    quality['required_acceptance_checks']=[key for key in acceptance if key not in ('accepted','exact_curve_on_surface_valid')];acceptance['accepted']=all(acceptance[key] for key in quality['required_acceptance_checks'])
    quality['topology_audit']=audit;quality['conforming_construction']=report;quality['construction_report']=str(raw_path)
    quality['representation'].update(classification='mixed_analytic_and_source_conforming_patches',experimental=True,not_an_all_analytic_reconstruction=True,
        source_recovered_area_pct=report['source_recovered_area_pct'],source_recovered_curved_area_pct=report['source_recovered_curved_area_pct'],source_transition_area_pct=report['source_transition_area_pct'],source_unchanged_facet_area_pct=report['source_unchanged_facet_area_pct'])
    quality['total_seconds']=time.perf_counter()-start;quality['source_sha256']=before
    output.with_suffix('.evaluation.json').write_text(json.dumps(quality,indent=2,default=str))
    if acceptance['accepted'] and runtime is not None:runtime['validated_shape']=roundtrip[0]
    return quality
