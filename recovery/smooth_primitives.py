"""Source-derived analytic recovery for bounded axis-aligned mechanical families."""
from pathlib import Path
from collections import Counter
import json,time
import numpy as np
import trimesh
from mesh2cad.fit import _circle2d


def circle(points,eps):
    p=np.asarray(points);cx,cy,r=_circle2d(p[:,0],p[:,1]);errors=abs(np.linalg.norm(p[:,:2]-[cx,cy],axis=1)-r)
    if len(p)<12 or max(errors)>eps:raise ValueError('Circular source boundary not supported')
    a=np.sort(np.arctan2(p[:,1]-cy,p[:,0]-cx));gaps=np.diff(np.r_[a,a[0]+2*np.pi])
    if max(gaps)>2*np.pi/10:raise ValueError('Circular boundary angular coverage is incomplete')
    return float(cx),float(cy),float(r)


def infer(mesh):
    if not mesh.is_watertight or not mesh.is_winding_consistent or mesh.volume<=0 or len(mesh.split(only_watertight=False))!=1:raise ValueError('Requires one closed consistently oriented solid mesh')
    v=np.asarray(mesh.vertices);bounds=mesh.bounds;span=np.ptp(v,axis=0);eps=max(span.max()*1e-5,1e-5);levels=np.unique(np.round(v[:,2]/eps).astype(np.int64))
    if len(levels)>256:raise ValueError('Too many axial levels for the bounded analytic primitive families')
    zs=[float(v[abs(v[:,2]/eps-level)<.51,2].mean()) for level in levels];groups=[v[abs(v[:,2]-z)<eps] for z in zs]
    # A complete Z-axis torus: all source vertices lie on one measured torus,
    # and topology plus both angular coverages reject partial rings/features.
    if mesh.euler_number==0 and len(zs)>=8:
        center=bounds.mean(0);rho=np.linalg.norm(v[:,:2]-center[:2],axis=1);R,zc,r=_circle2d(rho,v[:,2]);errors=abs(np.hypot(rho-R,v[:,2]-zc)-r)
        a=np.sort(np.unique(np.round(np.arctan2(v[:,1]-center[1],v[:,0]-center[0]),5)));b=np.sort(np.unique(np.round(np.arctan2(v[:,2]-zc,rho-R),5)))
        if R>r>0 and max(errors)<eps and max(np.diff(np.r_[a,a[0]+2*np.pi]))<.7 and max(np.diff(np.r_[b,b[0]+2*np.pi]))<.7:
            return {'family':'torus','center_mm':[float(center[0]),float(center[1]),float(zc)],'major_radius_mm':float(R),'minor_radius_mm':float(r),'vertex_fit_max_mm':float(max(errors))}
    if len(zs) not in (2,3) or mesh.euler_number!=(0 if len(zs)==2 else 2):raise ValueError('Not a supported measured primitive family')
    xmin,ymin=bounds[0,:2];xmax,ymax=bounds[1,:2]
    def corners(p):return np.array([(min(abs(x-xmin),abs(x-xmax))<eps and min(abs(y-ymin),abs(y-ymax))<eps) for x,y,z in p])
    if len(zs)==3:
        try:
            c0=circle(groups[0],eps);c2=circle(groups[2],eps)
            if np.linalg.norm(np.array(c0[:2])-c2[:2])<eps and c0[2]>c2[2]+eps:
                rr=np.linalg.norm(groups[1][:,:2]-c0[:2],axis=1)
                if max(np.minimum(abs(rr-c0[2]),abs(rr-c2[2])))<eps and len(groups[1])>=len(groups[0])+len(groups[2])-2:
                    return {'family':'stepped_shaft','center_xy_mm':list(c0[:2]),'base_radius_mm':c0[2],'stem_radius_mm':c2[2],'z_levels_mm':zs}
        except ValueError:pass
        lo,mid,hi=map(corners,groups)
        if lo.all() and lo.sum()==4 and mid.sum()==4 and not hi.any():
            c=circle(groups[2],eps);mc=circle(groups[1][~mid],eps)
            if np.max(abs(np.array(c)-mc))<eps and min(c[0]-xmin,xmax-c[0],c[1]-ymin,ymax-c[1])>c[2]+eps:
                return {'family':'boss_mount','box_bounds_xy_mm':bounds[:,:2].tolist(),'center_xy_mm':list(c[:2]),'boss_radius_mm':c[2],'z_levels_mm':zs}
    if len(zs)==2:
        masks=list(map(corners,groups))
        if all(m.sum()==4 for m in masks):
            cs=[circle(g[~m],eps) for g,m in zip(groups,masks)];c=cs[0]
            if np.max(abs(np.array(cs[0])-cs[1]))<eps and min(c[0]-xmin,xmax-c[0],c[1]-ymin,ymax-c[1])>c[2]+eps:
                return {'family':'drilled_plate','box_bounds_xy_mm':bounds[:,:2].tolist(),'center_xy_mm':list(c[:2]),'hole_radius_mm':c[2],'z_levels_mm':zs}
    raise ValueError('Not a supported measured primitive family')


def screen(mesh):
    try:return {'supported':True,**infer(mesh)}
    except (ValueError,np.linalg.LinAlgError):return {'supported':False}


def build(mesh,options):
    import cadquery as cq
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeTorus
    from OCP.gp import gp_Ax2,gp_Pnt,gp_Dir
    p=infer(mesh);family=p['family'];bore=options.bore_diameter_mm;gap=options.torus_major_radius_mm
    if gap is not None and family!='torus':raise ValueError('Major radius applies only to a full torus')
    if bore is not None and family=='torus':raise ValueError('Bore applies only to shaft, boss or drilled plate')
    if family=='torus':
        center=p['center_mm'];major=p['major_radius_mm'] if gap is None else gap
        if not p['minor_radius_mm']<major or not .5*p['major_radius_mm']<=major<=2*p['major_radius_mm']:raise ValueError('Torus major radius exceeds supported range')
        s=cq.Shape.cast(BRepPrimAPI_MakeTorus(gp_Ax2(gp_Pnt(*center),gp_Dir(0,0,1)),major,p['minor_radius_mm']).Shape())
    else:
        cx,cy=p['center_xy_mm'];zs=p['z_levels_mm'];z0,z1=zs[0],zs[-1]
        def cyl(r,z,h):return cq.Solid.makeCylinder(r,h,cq.Vector(cx,cy,z))
        if family=='stepped_shaft':s=cyl(p['base_radius_mm'],z0,zs[1]-z0).fuse(cyl(p['stem_radius_mm'],zs[1],z1-zs[1])).clean();limit=1.9*p['stem_radius_mm']
        else:
            b=np.array(p['box_bounds_xy_mm']);s=cq.Solid.makeBox(*(b[1]-b[0]),zs[1]-z0,cq.Vector(*b[0],z0))
            if family=='boss_mount':s=s.fuse(cyl(p['boss_radius_mm'],zs[1],z1-zs[1])).clean();limit=1.9*p['boss_radius_mm']
            else:limit=1.8*min(cx-b[0,0],b[1,0]-cx,cy-b[0,1],b[1,1]-cy)
        diameter=bore if bore is not None else 2*p.get('hole_radius_mm',0)
        if diameter:
            if diameter>limit:raise ValueError('Bore exceeds supported wall-clearance range')
            s=s.cut(cyl(diameter/2,z0-1,z1-z0+2))
    p['requested_features']={'bore_diameter_mm':bore,'torus_major_radius_mm':gap};return s.wrapped,p


def reconstruct(source,output,options,progress=None,runtime=None,samples=20000):
    from .validation import validate,digest
    from .topology_audit import stl_audit,step_audit
    from .occ_tools import faces_of,face_info
    from .editability import checked_edit_export
    from .cad_export import classify
    emit=progress or (lambda *a:None);start=time.perf_counter();source=Path(source);output=Path(output);mesh=trimesh.load(source,force='mesh',process=True);before=digest(source)
    emit('smooth_primitives','Fitting source-derived analytic cylinders, torus and planes')
    shape,construction=build(mesh,options);output.parent.mkdir(parents=True,exist_ok=True);raw,serialization=checked_edit_export(shape,output,require_exact=False)
    quality=validate(source,output,options.max_deviation_mm,samples,upstream={'faces_fallback':0,'unresolved_faces':0},proxy_deflection=.001,reverse_budget=max(samples+1000,10000))
    topo=step_audit(output,shape=raw);st=stl_audit(source)['exact_coordinate_weld'];counts=dict(Counter(face_info(f)['type'] for f in faces_of(raw)));checks=quality['acceptance'];checks.update(source_immutable=digest(source)==before,exact_curve_on_surface_valid=topo['exact_curve_on_surface_valid'],manifold_step_topology=topo['free_boundary_edges']==0 and topo['nonmanifold_or_invalid_edge_uses']==0,manifold_source_topology=all(st[k]==0 for k in ('boundary_edges','nonmanifold_edges','nonmanifold_vertex_links')),compact_analytic_geometry=len(faces_of(raw))<=12 and all(k in ('plane','cylinder','torus') for k in counts))
    if options.bore_diameter_mm is not None:
        radii=[face_info(f)['params']['radius'] for f in faces_of(raw) if face_info(f)['type']=='cylinder'];checks['requested_feature_dimensions_satisfied']=any(abs(r-options.bore_diameter_mm/2)<1e-6 for r in radii)
    if options.torus_major_radius_mm is not None:
        majors=[face_info(f)['params']['major'] for f in faces_of(raw) if face_info(f)['type']=='torus'];checks['requested_feature_dimensions_satisfied']=any(abs(r-options.torus_major_radius_mm)<1e-6 for r in majors)
    edited=options.bore_diameter_mm is not None or options.torus_major_radius_mm is not None
    if edited:
        expected_genus=1
        checks['design_topology_preserved']=quality['step_quality']['brep_closed_orientable_genus']==expected_genus and quality['step_quality']['solids']==1 and quality['step_quality']['shells']==1
        quality['declared_feature_edit']={'bore_diameter_mm':options.bore_diameter_mm,'torus_major_radius_mm':options.torus_major_radius_mm,'expected_boundary_genus':expected_genus}
    quality['required_acceptance_checks']=[k for k in checks if k not in ('accepted','exact_curve_on_surface_valid') and not (edited and k=='source_topology_preserved')];checks['accepted']=all(checks[k] for k in quality['required_acceptance_checks']);construction.update(serialization=serialization,surface_counts=counts,face_count=len(faces_of(raw)),method='Measured source vertices and existing circle least-squares fit; native exact analytic solid construction; no CAD reference lookup')
    quality.update(criteria_policy='smooth_primitives',strategy='smooth_primitives',strategy_options=options.model_dump(),construction_report=str(output.with_suffix('.construction.json')),total_seconds=time.perf_counter()-start)
    quality['reconstruction']={'status':'ready' if checks['accepted'] else 'above_tolerance' if classify(quality)['allowed'] else 'rejected','strategy':'smooth_primitives','message':'Source-derived compact analytic '+construction['family']+' reconstruction.','max_deviation_mm':options.max_deviation_mm,'smooth_faces':sum(v for k,v in counts.items() if k!='plane'),'parameters':construction,'design_edit':options.bore_diameter_mm is not None or options.torus_major_radius_mm is not None}
    quality['representation'].update(policy='analytic',classification='compact_analytic_primitives',faceted_fallback=False);quality['topology_audit']={'step':topo};quality['download']=classify(quality)
    output.with_suffix('.construction.json').write_text(json.dumps(construction,indent=2,default=lambda x:x.tolist() if hasattr(x,'tolist') else str(x)));output.with_suffix('.evaluation.json').write_text(json.dumps(quality,indent=2,default=str))
    if runtime is not None:runtime['validated_shape']=raw
    return quality
