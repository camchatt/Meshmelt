"""Bounded smooth reconstruction of closed, single-apex, annular-grid domes.

No filename, synthetic generator or reference CAD is consulted. Unsupported
meshes are declined; arbitrary scans/freeform objects are not supported.
"""
from pathlib import Path
from collections import deque,Counter
import json,time
import numpy as np
import trimesh


def measured_sections(mesh):
    if not mesh.is_watertight or not mesh.is_winding_consistent or mesh.volume<=0:
        raise ValueError('Smooth dome requires one closed consistently oriented mesh')
    if len(mesh.split(only_watertight=False))!=1:raise ValueError('Smooth dome requires one connected body')
    v=np.asarray(mesh.vertices);f=np.asarray(mesh.faces);eps=max(np.ptp(v,axis=0).max()*1e-6,1e-6)
    base=float(v[:,2].min());norm=np.asarray(mesh.face_normals)
    bottom=np.all(abs(v[f,2]-base)<eps,axis=1)
    if not bottom.any() or np.any(norm[bottom,2]>-.9):raise ValueError('Smooth dome requires a horizontal planar bottom')
    top=norm[:,2]>1e-5
    tf=f[top];edges=np.sort(np.concatenate([tf[:,[0,1]],tf[:,[1,2]],tf[:,[2,0]]]),axis=1)
    unique,counts=np.unique(edges,axis=0,return_counts=True);rim=np.unique(unique[counts==1])
    if not 12<=len(rim)<=256 or np.ptp(v[rim,2])>eps:raise ValueError('Smooth dome requires a level annular rim with 12–256 vertices')
    rim_z=float(v[rim,2].mean())
    if rim_z<=base+eps or not np.all(norm[~top&~bottom,2]**2<1e-8):raise ValueError('Smooth dome requires a vertical skirt below its rim')
    graph={int(i):set() for i in np.unique(tf)}
    for tri in tf:
        for a,b in zip(tri,np.roll(tri,1)):graph[int(a)].add(int(b));graph[int(b)].add(int(a))
    distance={int(i):0 for i in rim};q=deque(distance)
    while q:
        a=q.popleft()
        for b in graph[a]:
            if b not in distance:distance[b]=distance[a]+1;q.append(b)
    depth=max(distance.values());groups=[np.array([i for i,d in distance.items() if d==j]) for j in range(depth+1)]
    if not 4<=depth<=64 or len(groups[-1])!=1 or any(len(g)!=len(rim) for g in groups[:-1]):
        raise ValueError('Smooth dome requires regular closed annular sampling rings and a single apex')
    rings=[]
    for g in groups[:-1]:
        pts=v[g];center=pts[:,:2].mean(0);theta=np.arctan2(pts[:,1]-center[1],pts[:,0]-center[0]);pts=pts[np.argsort(theta)]
        if np.any(np.linalg.norm(pts[:,:2]-center,axis=1)<eps):raise ValueError('Degenerate dome ring')
        if rings:
            reference=rings[0][0,:2]-rings[0][:,:2].mean(0);angle=np.arctan2(reference[1],reference[0]);angles=np.arctan2(pts[:,1]-center[1],pts[:,0]-center[0]);start=int(np.argmin(abs(np.angle(np.exp(1j*(angles-angle))))));pts=np.roll(pts,-start,axis=0)
        rings.append(pts)
    apex=v[groups[-1][0]].copy();height=float(v[:,2].max()-base)
    if height<=rim_z-base+eps or np.any(np.diff([np.mean(r[:,2]) for r in rings])<=0):raise ValueError('Dome sections must rise monotonically toward the apex')
    # Ensure all source top vertices are represented; no holes or hidden details.
    if len(distance)!=len(np.unique(tf)):raise ValueError('Disconnected dome skin')
    return rings,apex,{'base_z_mm':base,'rim_z_mm':rim_z,'source_height_mm':height,'ring_count':len(rings),'vertices_per_ring':len(rim),'source_top_triangles':int(top.sum())}


def screen(mesh):
    try:
        _,_,info=measured_sections(mesh);return {'supported':True,**info}
    except ValueError as exc:return {'supported':False,'reason':str(exc)}


def seam_continuity(shape):
    from .occ_tools import faces_of,face_info
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.gp import gp_Pnt,gp_Vec
    results=[]
    for face in faces_of(shape):
        if face_info(face)['type'] not in ('bspline','extrusion'):continue
        a=BRepAdaptor_Surface(face)
        if not a.IsUClosed():raise ValueError('Dome periodic section seam is not closed')
        angles=[];gaps=[]
        for t in np.linspace(.05,.95,19):
            v=a.FirstVParameter()+t*(a.LastVParameter()-a.FirstVParameter());ns=[];points=[]
            for u in (a.FirstUParameter(),a.LastUParameter()):
                p=gp_Pnt();du=gp_Vec();dv=gp_Vec();a.D1(u,v,p,du,dv);n=np.cross([du.X(),du.Y(),du.Z()],[dv.X(),dv.Y(),dv.Z()]);n/=np.linalg.norm(n);ns.append(n);points.append(np.array([p.X(),p.Y(),p.Z()]))
            angles.append(float(np.degrees(np.arccos(np.clip(np.dot(*ns),-1,1)))));gaps.append(float(np.linalg.norm(points[0]-points[1])))
        results.append({'surface_type':face_info(face)['type'],'seam_max_normal_angle_deg':max(angles),'seam_max_gap_mm':max(gaps),'samples':len(angles)})
    return {'surfaces':results,'periodic_seam_G1_sampled':all(r['seam_max_normal_angle_deg']<.01 and r['seam_max_gap_mm']<1e-6 for r in results),'limitation':'Sampled periodic seam evidence; singular apex and intentional dome/skirt shoulder are excluded.'}


def build(mesh,height_mm=None,_rise_ratio=None,_iteration=0):
    import cadquery as cq
    from OCP.TColgp import TColgp_HArray1OfPnt
    from OCP.gp import gp_Pnt
    from OCP.GeomAPI import GeomAPI_Interpolate
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeVertex
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    from OCP.GeomAbs import GeomAbs_C2
    from recovery.occ_tools import solid_checks,faces_of,face_info
    rings,apex,info=measured_sections(mesh);base=info['base_z_mm'];rim=info['rim_z_mm'];original=info['source_height_mm']
    height=original if height_mm is None else float(height_mm)
    ratio=(height-(rim-base))/(original-(rim-base))
    if _rise_ratio is not None:ratio=_rise_ratio
    if not np.isfinite(height) or not .5<=ratio<=2:raise ValueError('Dome cap rise must be between 0.5 and 2 times its measured rise, above the fixed skirt')
    def adjust(pts):
        p=np.array(pts,copy=True);p[...,2]=rim+(p[...,2]-rim)*ratio;return p
    def wire(points):
        a=TColgp_HArray1OfPnt(1,len(points))
        for i,p in enumerate(points,1):a.SetValue(i,gp_Pnt(*map(float,p)))
        fit=GeomAPI_Interpolate(a,True,1e-8);fit.Perform()
        if not fit.IsDone():raise ValueError('Periodic dome section interpolation failed')
        return BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(fit.Curve()).Edge()).Wire()
    wires=[wire(adjust(r)) for r in rings]
    loft=BRepOffsetAPI_ThruSections(True,False,1e-7);loft.CheckCompatibility(False);loft.SetMaxDegree(5);loft.SetContinuity(GeomAbs_C2)
    loft.AddVertex(BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float,adjust(apex)))).Vertex())
    for w in reversed(wires):loft.AddWire(w)
    loft.Build()
    if not loft.IsDone():raise ValueError('Smooth dome loft failed')
    top=cq.Shape.cast(loft.Shape());skirt=cq.Solid.extrudeLinear(cq.Wire(wires[0]),[],cq.Vector(0,0,base-rim));solid=top.fuse(skirt).clean()
    checks=solid_checks(solid.wrapped)
    if not checks['closed_solid'] or checks['solids']!=1:raise ValueError('Smooth dome did not form one valid closed solid')
    from .editability import _precise_bounds
    measured_bounds=_precise_bounds(solid.wrapped);measured_height=float(measured_bounds[1,2]-base)
    if height_mm is not None and abs(measured_height-height)>.001:
        if _iteration>=3:raise ValueError('Requested CAD height could not be reached by section regeneration')
        return build(mesh,height_mm,ratio*(height-(rim-base))/(measured_height-(rim-base)),_iteration+1)
    spline_details=[]
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    for face in faces_of(solid.wrapped):
        if face_info(face)['type']=='bspline':
            spline=BRepAdaptor_Surface(face).BSpline();spline_details.append({'u_degree':spline.UDegree(),'v_degree':spline.VDegree(),'u_poles':spline.NbUPoles(),'v_poles':spline.NbVPoles(),'u_periodic':spline.IsUPeriodic()})
    report={**info,'bspline_surfaces':spline_details,'measured_cad_height_mm':measured_height,'measured_cad_bounds_mm':measured_bounds.tolist(),'height_calibration_iterations':_iteration,'height_mm':height,'cap_rise_scale':ratio,'representation':'compact continuous B-spline dome with smooth periodic skirt and planar bottom','surface_counts':dict(Counter(face_info(f)['type'] for f in faces_of(solid.wrapped))),'face_count':len(solid.Faces()),'section_interpolation':'periodic cubic interpolation; C1 at angular seam, C2 away from seam; continuous degree <=5 loft','source_geometry_used':'original mesh vertex sections recovered by topology; no CAD reference or generator used'}
    return solid.wrapped,report


def reconstruct(source,output,options,progress=None,runtime=None,samples=20000):
    from .validation import validate,digest
    from .topology_audit import stl_audit,step_audit
    from .occ_tools import read_step,faces_of,face_info
    from .editability import checked_edit_export
    emit=progress or (lambda *a:None);start=time.perf_counter();source=Path(source);output=Path(output);before=digest(source);output.parent.mkdir(parents=True,exist_ok=True)
    mesh=trimesh.load(str(source),force='mesh',process=True)
    emit('smooth_dome','Recovering measured periodic sections and fitting a continuous B-spline dome')
    shape,construction=build(mesh,options.dome_height_mm)
    construction['smoothness']=seam_continuity(shape)
    raw,serialization=checked_edit_export(shape,output,require_exact=False);construction['serialization']=serialization
    construction['smoothness']=seam_continuity(raw)
    design=mesh.copy();rim=construction['rim_z_mm'];mask=design.vertices[:,2]>rim
    design.vertices[mask,2]=rim+(design.vertices[mask,2]-rim)*construction['cap_rise_scale']
    edited=options.dome_height_mm is not None and abs(construction['cap_rise_scale']-1)>1e-9
    target=source
    if edited:
        target=output.with_suffix('.design-reference.stl');design.export(target)
    emit('validate','Measuring smooth CAD against the source-derived design mesh and checking raw STEP topology')
    quality=validate(target,output,options.max_deviation_mm,samples,proxy_deflection=.005,reverse_budget=max(samples+1000,10000),upstream={'faces_fallback':0,'unresolved_faces':0},shape_observer=None)
    topology=step_audit(output,shape=raw);source_topology=stl_audit(source)['exact_coordinate_weld'];checks=quality['acceptance']
    checks.update(source_immutable=digest(source)==before,manifold_source_topology=all(source_topology[k]==0 for k in ('boundary_edges','nonmanifold_edges','nonmanifold_vertex_links')),manifold_step_topology=topology['free_boundary_edges']==0 and topology['nonmanifold_or_invalid_edge_uses']==0,exact_curve_on_surface_valid=topology['exact_curve_on_surface_valid'],compact_smooth_dome=construction['face_count']<=6 and construction['surface_counts'].get('bspline',0)>0)
    # Height edits are checked against explicitly transformed source design, while
    # baseline/source fit remains mandatory via the same construction at scale 1.
    if edited:
        baseline=output.with_name(output.stem+'-source-fit.step');base_shape,_=build(mesh);base_raw,base_serial=checked_edit_export(base_shape,baseline,require_exact=False)
        base_quality=validate(source,baseline,options.max_deviation_mm,samples,proxy_deflection=.005,reverse_budget=max(samples+1000,10000),upstream={'faces_fallback':0,'unresolved_faces':0})
        checks['baseline_source_fit_within_target']=bool(base_quality['acceptance']['sampled_fidelity_within_target'])
        bounds=np.array(quality['step_quality']['bbox_mm']);base_bounds=np.array(base_quality['step_quality']['bbox_mm']);footprint_delta=float(np.max(abs(bounds[:,:2]-base_bounds[:,:2])))
        checks['horizontal_footprint_preserved']=footprint_delta<=.001
        construction['horizontal_footprint_bounds_change_mm']=footprint_delta
        quality['baseline_source_fit']={'fidelity':base_quality['fidelity'],'serialization':base_serial,'step':str(baseline),'bbox_mm':base_quality['step_quality']['bbox_mm']}
        quality['original_source_fidelity']=validate(source,output,options.max_deviation_mm,samples,proxy_deflection=.005,reverse_budget=max(samples+1000,10000),upstream={'faces_fallback':0,'unresolved_faces':0})['fidelity']
    checks['periodic_seam_smooth']=construction['smoothness']['periodic_seam_G1_sampled']
    construction['serialized_cad_bounds_mm']=quality['step_quality']['bbox_mm']
    construction['serialized_cad_height_mm']=quality['step_quality']['bbox_mm'][1][2]-construction['base_z_mm']
    checks['required_height_satisfied']=options.dome_height_mm is None or abs(construction['serialized_cad_height_mm']-options.dome_height_mm)<=.001
    quality['required_acceptance_checks']=[k for k in checks if k not in ('accepted','exact_curve_on_surface_valid')];checks['accepted']=all(checks[k] for k in quality['required_acceptance_checks'])
    quality.update(criteria_policy='smooth_reconstruction',strategy='smooth_dome',strategy_options=options.model_dump(),source_sha256=before,total_seconds=time.perf_counter()-start,construction_report=str(output.with_suffix('.construction.json')))
    quality['representation'].update(classification=construction['representation'],policy='analytic',freshly_built_from_uploaded_mesh=True,faceted_fallback=False)
    quality['reconstruction']={'status':'ready' if checks['accepted'] else 'rejected','strategy':'smooth_dome','message':construction['representation'],'max_deviation_mm':options.max_deviation_mm,'smooth_faces':sum(n for k,n in construction['surface_counts'].items() if k!='plane'),'source_triangles_replaced':construction['source_top_triangles'],'dome_parameters':construction,'design_edit':edited,'fidelity_reference':'height-adjusted source mesh' if edited else 'original source mesh'}
    quality['topology_audit']={'step':topology,'mesh':stl_audit(source)};quality['limitations']=['Only closed annular-grid, single-apex domes with level rim, vertical skirt and flat base are supported.','Periodic interpolation is C1 at its seam; mesh-distance checks are sampled, not global error bounds.','Height changes regenerate spline sections from the original source; original mesh fidelity is not asserted for a changed design.']
    output.with_suffix('.construction.json').write_text(json.dumps(construction,indent=2,default=str));output.with_suffix('.evaluation.json').write_text(json.dumps(quality,indent=2,default=str))
    if runtime is not None:runtime['validated_shape']=raw
    return quality
