"""Bounded measured bolt reconstruction; smooth intent and mesh facts stay separate."""
from __future__ import annotations
import hashlib,json,math,time
from typing import Literal
from pathlib import Path
import numpy as np
import trimesh
from pydantic import BaseModel,ConfigDict,Field,model_validator
from .thread_analysis import analyze_thread,radial_sections
from .thread_kernel import ThreadPlan,construct_thread


class UnsupportedBolt(ValueError):pass


class BoltPlan(BaseModel):
    model_config=ConfigDict(extra='forbid',frozen=True,allow_inf_nan=False)
    operation:Literal['reconstruct_measured_bolt']='reconstruct_measured_bolt'
    source_sha256:str
    user_targets:dict[str,float]
    thread:ThreadPlan
    head_bottom_mm:float
    head_chamfer_start_mm:float
    head_radius_mm:float
    head_top_radius_mm:float
    overall_length_mm:float
    recess_profile_mm:tuple[tuple[float,float],...]
    recess_representation:Literal['measured_polygon_extrusion']='measured_polygon_extrusion'
    recess_apex_mm:float
    recess_cone_slope:float
    tip_radius_mm:float
    tip_cone_slope:float
    runout_start_mm:float
    runout_end_mm:float
    runout_sections_mm:tuple[tuple[float,tuple[tuple[float,float],...]],...]
    origin_mm:tuple[float,float,float]
    basis:tuple[tuple[float,float,float],...]

    @model_validator(mode='after')
    def bounded(self):
        from .thread_intent import validate_intent
        targets=validate_intent(self.user_targets,'analytic')
        if abs(self.head_radius_mm*2-targets['head_diameter_mm'])>1e-8 or abs(self.overall_length_mm-targets['overall_length_mm'])>1e-8 or abs(self.thread.pitch_mm-targets['thread_pitch_mm'])>1e-8:raise ValueError('operation dimensions must equal explicit user targets')
        basis=np.array(self.basis)
        if basis.shape!=(3,3) or not np.isfinite(basis).all() or not np.allclose(basis.T@basis,np.eye(3),atol=1e-7) or np.linalg.det(basis)<.999999:raise ValueError('placement basis must be orthonormal and right handed')
        if not 0<self.head_bottom_mm<self.head_chamfer_start_mm<self.overall_length_mm:raise ValueError('invalid head intervals')
        if not self.head_bottom_mm<self.recess_apex_mm<self.overall_length_mm:raise ValueError('recess must remain blind in head')
        if not 6<=len(self.recess_profile_mm)<=256:raise ValueError('recess profile outside bounded scope')
        if not 0<self.runout_start_mm<self.runout_end_mm<=self.head_bottom_mm+.05:raise ValueError('invalid thread runout')
        return self


def infer_bolt_plan(mesh_path,intent,refine_transition=False):
    source=Path(mesh_path);mesh=trimesh.load(str(source),force='mesh',process=True)
    report=analyze_thread(source);hyp=report.get('thread_hypothesis',{})
    if not hyp.get('supported') or hyp.get('start_count')!=1:raise UnsupportedBolt('No supported single-start helical feature was measured')
    origin=np.asarray(report['measured']['axis_origin_mm']);basis=np.asarray(report['measured']['axis_basis'])
    points=(np.asarray(mesh.vertices)-origin)@basis
    local=trimesh.Trimesh(vertices=points,faces=mesh.faces,process=False)
    height=float(np.ptp(points[:,2]));radii=np.linalg.norm(points[:,:2],axis=1)
    expected={'thread_pitch_mm':hyp['pitch_mm'],'head_diameter_mm':2*float(radii.max()),'overall_length_mm':height}
    for key,measured in expected.items():
        if abs(float(intent[key])-measured)>.01:raise UnsupportedBolt(f'User target {key}={intent[key]} conflicts with measured {measured:.6g}')
    pitch=float(intent['thread_pitch_mm']);head_radius=float(intent['head_diameter_mm'])/2
    from mesh2cad.segment import Segmenter
    seg=Segmenter(local)
    axial=[float(seg.pcent[i,2]) for i in range(seg.np) if abs(seg.pnormal[i,2])>.99999 and seg.parea[i]>1]
    head_bottom=min(axial,key=lambda z:abs(z-report['measured']['head_start_axial_mm']))
    outer=(radii>head_radius*.9)&(points[:,2]>=head_bottom-1e-4)
    levels=np.unique(np.round(points[outer,2],5))
    if len(levels)!=3:raise UnsupportedBolt('Head end profile is not the supported measured cylinder plus chamfer')
    chamfer=float(levels[-2]);top=float(intent['overall_length_mm'])
    top_radius=float(radii[outer & (abs(points[:,2]-height)<1e-4)].max())
    # Fold original vertices by the confirmed pitch. Cluster repeated landmarks
    # at 0.004 mm axial separation, reporting within-cluster spread separately.
    shaft=(points[:,2]>2*pitch)&(points[:,2]<head_bottom-2*pitch)
    theta=np.arctan2(points[shaft,1],points[shaft,0]);hand=1 if hyp['handedness']=='right' else -1
    phase=(points[shaft,2]-hand*pitch*theta/(2*np.pi))%pitch;rr=radii[shaft]
    order=np.argsort(phase);groups=np.split(order,np.flatnonzero(np.diff(phase[order])>.004)+1)
    landmarks=np.array([(np.median(phase[g]),np.median(rr[g])) for g in groups])
    if not 5<=len(landmarks)<=28:raise UnsupportedBolt('Repeated thread profile landmarks are not stable enough for bounded reconstruction')
    root_index=int(landmarks[:,1].argmin());root_phase=float(landmarks[root_index,0]);root_radius=float(landmarks[root_index,1])
    crest_radius=float(landmarks[:,1].max());q=(landmarks[:,0]-root_phase)%pitch
    order=np.argsort(q);profile=[(-pitch/2+.001,root_radius)]
    profile += [(float(q[i]-pitch/2),float(landmarks[i,1])) for i in order if .002<q[i]<pitch-.002]
    profile += [(pitch/2-.001,root_radius)]
    center_phase=(root_phase+pitch/2)%pitch
    thread=ThreadPlan(root_radius_mm=root_radius,crest_radius_mm=crest_radius,pitch_mm=pitch,
                      length_mm=head_bottom+.02,root_width_mm=pitch-.002,crest_width_mm=.01,
                      handedness=hyp['handedness'],phase_radians=-hand*2*np.pi*center_phase/pitch,
                      profile_points_mm=tuple(profile))
    # Tip taper and thread runout are fitted from full angular section envelopes.
    z,angles,sections=radial_sections(local,np.zeros(3),np.eye(3),24,1600)
    maximum=sections.max(0);minimum=sections.min(0)
    tip=(z<2*pitch)&(maximum<crest_radius-.05)&np.isfinite(maximum)
    if tip.sum()<3:raise UnsupportedBolt('Unresolved thread tip geometry')
    slope,tip_radius=np.polyfit(z[tip],maximum[tip],1)
    tail=(z>head_bottom-2*pitch)&(z<head_bottom)&(minimum>root_radius+.1)&(minimum<crest_radius-.05)
    if tail.sum()<3:raise UnsupportedBolt('Unresolved thread runout geometry')
    run_slope,run_intercept=np.polyfit(z[tail],minimum[tail],1)
    run_start=(root_radius-run_intercept)/run_slope;run_end=(crest_radius-run_intercept)/run_slope
    section_start=max(2*pitch,float(run_start)-.8*pitch)
    section_end=head_bottom-.002
    section_zs=np.linspace(section_start,section_end,max(12,int(np.ceil((section_end-section_start)/.08))))
    if refine_transition:
        from .section_profiles import radial_profile_at_z
        dense_angles=np.arange(96)*2*np.pi/96
    else:
        dense_z,dense_angles,dense=radial_sections(local,np.zeros(3),np.eye(3),96,1800)
    runout_sections=[]
    for zz in section_zs:
        # Measure this plane directly. Axial interpolation across the head's
        # shoulder blends shaft/head radii and invents a bulge below the head.
        radii_at_z=radial_profile_at_z(local,zz,dense_angles) if refine_transition else np.array([np.interp(zz,dense_z,row) for row in dense])
        xy=np.column_stack((radii_at_z*np.cos(dense_angles),radii_at_z*np.sin(dense_angles)))
        runout_sections.append((float(zz),tuple(map(tuple,xy))))
    thread=ThreadPlan(**(thread.model_dump()|{'length_mm':section_start}))
    # Read the actual lobed recess boundary, never replace it by a circular hole.
    section_z=head_bottom+.8*(top-head_bottom)
    section=local.section(plane_normal=[0,0,1],plane_origin=[0,0,section_z])
    loops=[p for p in section.discrete if np.linalg.norm(p[:,:2],axis=1).max()<head_radius*.8]
    if len(loops)!=1:raise UnsupportedBolt('Expected one measured blind recess profile')
    recess=loops[0][:-1,:2]
    inner=(radii<head_radius*.7)&(points[:,2]>head_bottom+.5)
    apex=float(points[inner,2].min())
    samples=[]
    for zz in np.linspace(apex+.05,apex+.6,5):
        cross=local.section(plane_normal=[0,0,1],plane_origin=[0,0,zz])
        inner_loops=[p for p in cross.discrete if np.linalg.norm(p[:,:2],axis=1).max()<head_radius*.7]
        if len(inner_loops)!=1:raise UnsupportedBolt('Cannot establish the recess bottom cone')
        radial=np.linalg.norm(inner_loops[0][:,:2],axis=1)
        samples.append((zz-apex,float(np.median(radial))))
    samples=np.array(samples);cone_slope=float(samples[:,0]@samples[:,1]/(samples[:,0]@samples[:,0]))
    cone_error=float(abs(samples[:,1]-cone_slope*samples[:,0]).max())
    if cone_error>.01:raise UnsupportedBolt('Recess bottom is not the supported measured conical finish')
    plan=BoltPlan(source_sha256=report['source_sha256'],user_targets=intent,thread=thread,
                  head_bottom_mm=head_bottom,head_chamfer_start_mm=chamfer,head_radius_mm=head_radius,
                  head_top_radius_mm=top_radius,overall_length_mm=top,recess_profile_mm=tuple(map(tuple,recess)),
                  recess_apex_mm=apex,recess_cone_slope=cone_slope,tip_radius_mm=float(tip_radius),tip_cone_slope=float(slope),
                  runout_start_mm=float(run_start),runout_end_mm=float(run_end),runout_sections_mm=tuple(runout_sections),origin_mm=tuple(origin),basis=tuple(map(tuple,basis)))
    report['profile_landmarks_phase_radius_mm']=landmarks.tolist()
    report['profile_cluster_radial_spread_mm']=[float(np.ptp(rr[g])) for g in groups]
    report['recess_cone_section_fit_max_mm']=cone_error
    if refine_transition:
        report['runout_section_sampling']={'method':'direct source triangle/plane intersection and radial rays; no axial interpolation',
                                           'sections':len(runout_sections),'angular_rays':len(dense_angles),
                                           'source_sha256':report['source_sha256'],
                                           'last_section_radius_bounds_mm':[float(radii_at_z.min()),float(radii_at_z.max())]}
    return plan,report


def construct_bolt(plan:BoltPlan,progress=None,refine_transition=False,diagnostic_directory=None,merge_thread_flanks=False,smooth_thread_flanks=False):
    if not isinstance(refine_transition,bool):raise TypeError("refine_transition must be boolean")
    if not isinstance(merge_thread_flanks,bool) or not isinstance(smooth_thread_flanks,bool):raise TypeError('flank composition flags must be boolean')
    if smooth_thread_flanks and not merge_thread_flanks:raise ValueError('C1 smoothing requires explicit flank support composition')
    if refine_transition:
        if merge_thread_flanks:raise ValueError('Do not combine the independent transition and flank experiments')
        from .brep_refinement import construct_refined_bolt
        return construct_refined_bolt(plan,progress,diagnostic_directory)
    from OCP.gp import gp_Ax2,gp_Ax3,gp_Pnt,gp_Dir,gp_Vec,gp_Trsf
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder,BRepPrimAPI_MakeCone,BRepPrimAPI_MakePrism
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse,BRepAlgoAPI_Cut,BRepAlgoAPI_Common
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeFace,BRepBuilderAPI_Transform
    from OCP.GeomAPI import GeomAPI_Interpolate
    from OCP.TColgp import TColgp_HArray1OfPnt
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    from .occ_tools import solid_checks
    emit=progress or (lambda stage,message:None)
    operation_index=0
    def cylinder(radius,z,height):return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0,0,z),gp_Dir(0,0,1)),radius,height).Shape()
    def cone(r0,r1,z,height):return BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(0,0,z),gp_Dir(0,0,1)),r0,r1,height).Shape()
    def boolean(cls,a,b):
        nonlocal operation_index
        operation_index+=1;emit('build',f'Native {cls.__name__} operation {operation_index}')
        operation=cls(a,b);operation.Build()
        if not operation.IsDone():raise RuntimeError(f'Native {cls.__name__} failed')
        return operation.Shape()
    emit('build','Constructing measured helical thread')
    shaft,thread_log=construct_thread(plan.thread)
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    unify=ShapeUpgrade_UnifySameDomain(shaft,True,True,False);unify.SetLinearTolerance(1e-6);unify.Build()
    if solid_checks(unify.Shape())['closed_solid']:shaft=unify.Shape()
    emit('build','Interpolating measured thread-end sections')
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.BRepTools import BRepTools
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
    from OCP.ShapeFix import ShapeFix_Solid
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Circ,gp_Pln
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_SHELL
    from .occ_tools import faces_of
    def cap_at(face,z):
        surf=BRepAdaptor_Surface(face)
        return surf.GetType()==GeomAbs_Plane and abs(abs(surf.Plane().Axis().Direction().Z())-1)<1e-6 and abs(surf.Plane().Location().Z()-z)<1e-5
    cap=next(f for f in faces_of(shaft) if cap_at(f,plan.thread.length_mm))
    start_wire=BRepTools.OuterWire_s(cap)
    loft=BRepOffsetAPI_ThruSections(True,True,1e-4);loft.CheckCompatibility(True)
    loft.AddWire(start_wire)
    for zz,xy in plan.runout_sections_mm[1:]:
        array=TColgp_HArray1OfPnt(1,len(xy))
        for i,(x,y) in enumerate(xy,1):array.SetValue(i,gp_Pnt(x,y,zz))
        curve=GeomAPI_Interpolate(array,True,1e-6);curve.Perform()
        if not curve.IsDone():raise RuntimeError('Runout section interpolation failed')
        loft.AddWire(BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(curve.Curve()).Edge()).Wire())
    end_wire=BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(0,0,plan.head_bottom_mm),gp_Dir(0,0,1)),plan.thread.crest_radius_mm)).Edge()).Wire()
    loft.AddWire(end_wire)
    emit('build','Lofting ruled measured thread-end sections from exact CAD boundary');loft.Build()
    if not loft.IsDone():raise RuntimeError('Measured runout loft failed')
    head=cylinder(plan.head_radius_mm,plan.head_bottom_mm,plan.head_chamfer_start_mm-plan.head_bottom_mm)
    chamfer=cone(plan.head_radius_mm,plan.head_top_radius_mm,plan.head_chamfer_start_mm,plan.overall_length_mm-plan.head_chamfer_start_mm)
    head=boolean(BRepAlgoAPI_Fuse,head,chamfer)
    head_cap=next(f for f in faces_of(head) if cap_at(f,plan.head_bottom_mm))
    annulus=BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0,0,plan.head_bottom_mm),gp_Dir(0,0,1)),BRepTools.OuterWire_s(head_cap),True)
    annulus.Add(TopoDS.Wire_s(end_wire.Reversed()))
    sewing=BRepBuilderAPI_Sewing(2e-6)
    for face in faces_of(shaft):
        if not cap_at(face,plan.thread.length_mm):sewing.Add(face)
    for face in faces_of(loft.Shape()):
        if not cap_at(face,plan.thread.length_mm) and not cap_at(face,plan.head_bottom_mm):sewing.Add(face)
    for face in faces_of(head):
        if not cap_at(face,plan.head_bottom_mm):sewing.Add(face)
    sewing.Add(annulus.Face())
    emit('build','Sewing shared CAD boundaries of shaft, measured runout and head');sewing.Perform()
    shell=TopExp_Explorer(sewing.SewedShape(),TopAbs_SHELL)
    if not shell.More():raise RuntimeError('Assembled bolt has no closed shell')
    body=ShapeFix_Solid().SolidFromShell(TopoDS.Shell_s(shell.Current()))
    if not solid_checks(body)['closed_solid']:
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib
        gaps=[]
        for i in range(1,sewing.NbFreeEdges()+1):
            box=Bnd_Box();BRepBndLib.AddOptimal_s(sewing.FreeEdge(i),box,False,False);gaps.append(box.Get())
        raise RuntimeError(f'Shared-boundary bolt sewing did not close: free={sewing.NbFreeEdges()}, multiple={sewing.NbMultipleEdges()}, bounds={gaps}, checks={solid_checks(body)}')
    tip_height=(plan.head_radius_mm+1-plan.tip_radius_mm)/plan.tip_cone_slope
    tip=cone(plan.tip_radius_mm,plan.head_radius_mm+1,0,tip_height)
    tip=boolean(BRepAlgoAPI_Fuse,tip,cylinder(plan.head_radius_mm+1,tip_height,plan.overall_length_mm+1-tip_height))
    body=boolean(BRepAlgoAPI_Common,body,tip)
    # Preserve the measured section as one explicit CAD extrusion.  This avoids
    # inventing unmeasured spline curvature and ill-conditioned seam trimming.
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon
    polygon=BRepBuilderAPI_MakePolygon()
    for x,y in plan.recess_profile_mm:polygon.Add(gp_Pnt(x,y,plan.recess_apex_mm))
    polygon.Close();wire=polygon.Wire()
    face=BRepBuilderAPI_MakeFace(wire).Face()
    height=plan.overall_length_mm-plan.recess_apex_mm+1
    prism=BRepPrimAPI_MakePrism(face,gp_Vec(0,0,height)).Shape()
    bottom=cone(0,plan.recess_cone_slope*height,plan.recess_apex_mm,height)
    tool=boolean(BRepAlgoAPI_Common,prism,bottom)
    result=boolean(BRepAlgoAPI_Cut,body,tool)
    # Native booleans can leave stale SameParameter flags. Recompute pcurves
    # without moving the model or inflating the joining tolerance.
    from OCP.BRepLib import BRepLib
    BRepLib.SameParameter_s(result,1e-6,True)
    checks=solid_checks(result)
    if not checks['closed_solid'] or checks['solids']!=1:raise RuntimeError(f'Reconstructed bolt is not one valid closed solid: {checks}')
    flank_composition=None
    if merge_thread_flanks:
        from .support_join import join_native_flank_faces
        emit('build','Composing exact final flank supports and remapping their original trimmed boundaries')
        try:
            composed,flank_composition=join_native_flank_faces(result,plan.thread,smooth_flanks=smooth_thread_flanks)
            result=composed;flank_composition['status']='applied'
        except (ValueError,RuntimeError) as exc:
            flank_composition={'status':'not_applicable' if isinstance(exc,ValueError) else 'rejected_keep_original',
                               'reason':str(exc),'source_geometry_modified':False,'candidate_geometry_preserved':True}
            emit('build','Support composition was not applied; retaining the original valid CAD surfaces')
    basis=np.array(plan.basis);transform=gp_Trsf()
    transform.SetDisplacement(gp_Ax3(),gp_Ax3(gp_Pnt(*plan.origin_mm),gp_Dir(*basis[:,2]),gp_Dir(*basis[:,0])))
    result=BRepBuilderAPI_Transform(result,transform,True).Shape()
    return result,{'plan':plan.model_dump(),'thread_operation':thread_log,'kernel_checks':checks,
                   **({'flank_support_composition':flank_composition} if merge_thread_flanks else {})}


def evaluate_features(mesh_path,step_path,plan,evidence,tolerance,reuse=None,shape=None):
    """Independent geometric checks on reimported output, not plan metadata."""
    from .occ_tools import read_step
    from .surface_proxy import surface_proxy
    from .validation import distances,statistics
    from .thread_analysis import fit_screw_symmetry
    from OCP.gp import gp_Pnt,gp_Trsf,gp_Ax3,gp_Dir
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopoDS import TopoDS
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    if shape is None:shape=read_step(step_path)
    mesh=trimesh.load(str(mesh_path),force='mesh',process=True)
    cached=reuse.lookup(step_path,.001) if reuse is not None else None
    if cached is None:
        vertices,faces,*_=surface_proxy(shape,.001)
        distance,*_=distances(np.asarray(mesh.vertices),vertices,faces)
    else:
        vertices,faces=cached.vertices,cached.faces
        distance,*_=cached.query(np.asarray(mesh.vertices))
    origin=np.array(plan.origin_mm);basis=np.array(plan.basis)
    transform=gp_Trsf();transform.SetDisplacement(gp_Ax3(gp_Pnt(*origin),gp_Dir(*basis[:,2]),gp_Dir(*basis[:,0])),gp_Ax3())
    local=BRepBuilderAPI_Transform(shape,transform,True).Shape();box=Bnd_Box();BRepBndLib.AddOptimal_s(local,box,False,False)
    bounds=np.array(box.Get()).reshape(2,3);extent=np.diff(bounds,axis=0)[0]
    dimensions={'head_diameter_mm':float(max(extent[:2])),'overall_length_mm':float(extent[2])}
    dims_pass=abs(dimensions['head_diameter_mm']-plan.user_targets['head_diameter_mm'])<=tolerance and abs(dimensions['overall_length_mm']-plan.user_targets['overall_length_mm'])<=tolerance
    proxy=trimesh.Trimesh(vertices=vertices,faces=faces,process=False)
    z,theta,r=radial_sections(proxy,origin,basis,12,800)
    selected=(z>2*plan.thread.pitch_mm)&(z<plan.thread.length_mm-plan.thread.pitch_mm)
    measured=fit_screw_symmetry(z[selected],theta,r[:,selected])
    target=evidence['thread_hypothesis']
    helix_pass=bool(measured.get('supported') and measured['handedness']==target['handedness'] and abs(measured['pitch_mm']-plan.user_targets['thread_pitch_mm'])<=tolerance)
    dimensions['measured_thread_pitch_mm']=measured.get('pitch_mm')
    dims_pass=dims_pass and helix_pass
    explorer=TopExp_Explorer(local,TopAbs_SOLID);classifier=BRepClass3d_SolidClassifier(TopoDS.Solid_s(explorer.Current()))
    xy=np.array(plan.recess_profile_mm);radii=np.linalg.norm(xy,axis=1)
    probes=[('blind_bottom_material',(0,0,plan.recess_apex_mm-.05),'TopAbs_State.TopAbs_IN'),
            ('recess_open_above_bottom',(0,0,plan.recess_apex_mm+.2),'TopAbs_State.TopAbs_OUT')]
    for name,index,delta,expected in [('recess_valley_material',int(radii.argmin()),.1,'TopAbs_State.TopAbs_IN'),('recess_lobe_void',int(radii.argmax()),-.1,'TopAbs_State.TopAbs_OUT')]:
        point=xy[index]*(radii[index]+delta)/radii[index]
        probes.append((name,(*point,plan.overall_length_mm-.5),expected))
    witness={}
    for name,point,expected in probes:
        classifier.Perform(gp_Pnt(*point),1e-6);actual=str(classifier.State())
        witness[name]={'local_point_mm':list(point),'expected':expected,'actual':actual,'passed':actual==expected}
    vertex=statistics(distance,tolerance)
    radius_errors={key:abs(measured.get(key,float('inf'))-target[key]) for key in ('root_radius_mm','crest_radius_mm')}
    profile_fit={'supported':False,'method':'Independent periodic radial templates in the same measured frame and phase, evaluated at identical normalized phase samples.'}
    if measured.get('supported'):
        source_profile=np.asarray(target['profile_phase_radius']);output_profile=np.asarray(measured['profile_phase_radius'])
        radial_error=output_profile[:,1]-np.interp(output_profile[:,0],source_profile[:,0],source_profile[:,1],period=1.)
        profile_fit.update(supported=True,rms_mm=float(np.sqrt(np.mean(radial_error**2))),max_mm=float(abs(radial_error).max()))
    profile_supported=all(error<=tolerance for error in radius_errors.values()) and profile_fit.get('max_mm',float('inf'))<=tolerance
    diagnostic_budget=bool(vertex['max_mm']+.001<=tolerance)
    # Smooth intent was explicitly chosen over literal mesh matching.  The
    # numerical vertex budget remains diagnostic; it is not a new user target.
    support=bool(helix_pass and profile_supported and all(v['passed'] for v in witness.values()))
    local_vertices=(np.asarray(mesh.vertices)-origin)@basis
    locations={}
    for name,lo,hi in [('tip',0,2*plan.thread.pitch_mm),('periodic_thread',2*plan.thread.pitch_mm,plan.thread.length_mm),('measured_runout',plan.thread.length_mm,plan.head_bottom_mm),('head_and_recess',plan.head_bottom_mm,plan.overall_length_mm+.001)]:
        selected=(local_vertices[:,2]>=lo)&(local_vertices[:,2]<hi)
        if selected.any():locations[name]=statistics(distance[selected],tolerance)
    return {'user_dimensions_satisfied':bool(dims_pass),'thread_feature_evidence_supported':support,
            'actual_dimensions_mm':dimensions,'source_vertex_fit':vertex,'source_vertex_proxy_deflection_mm':.001,
            'source_vertex_support_budget_mm':tolerance,'candidate_thread_measurement':measured,
            'source_vertex_diagnostic_budget_satisfied':diagnostic_budget,
            'thread_root_crest_measurement_errors_mm':radius_errors,
            'thread_periodic_profile_fit':profile_fit,'source_vertex_fit_by_feature':locations,
            'support_budget_authority':'Declared internal numerical source-feature support criterion; not a user-confirmed manufacturing tolerance.',
            'recess_material_witnesses':witness,
            'criterion_explanation':'Smooth user intent requires independently measured output helix chirality/pitch, measured root/crest agreement and blind lobed-recess material witnesses. Full source vertex and bidirectional facet deviations remain reported diagnostics; the internal vertex budget is not a manufacturing tolerance or acceptance target.'}


def reconstruct_intent(mesh_path,step_path,tolerance,intent,progress=None,samples=20000,reuse_validation=True,refine_transition=False,merge_thread_flanks=True,smooth_thread_flanks=True,runtime=None):
    from .thread_intent import validate_intent
    from .validation import validate,digest
    from .topology_audit import step_audit,stl_audit
    from mesh2cad.brep import write_step
    emit=progress or (lambda stage,message:None)
    if not isinstance(refine_transition,bool):raise TypeError('refine_transition must be boolean')
    if not isinstance(merge_thread_flanks,bool) or not isinstance(smooth_thread_flanks,bool):raise TypeError('flank composition flags must be boolean')
    if smooth_thread_flanks and not merge_thread_flanks:raise ValueError('C1 smoothing requires explicit flank support composition')
    intent=validate_intent(intent,'analytic');source=Path(mesh_path).resolve();output=Path(step_path).resolve()
    output.parent.mkdir(parents=True,exist_ok=True);start=time.perf_counter();before=digest(source)
    emit('fit','Measuring axis, large features and screw-symmetry evidence against explicit user targets')
    try:plan,evidence=infer_bolt_plan(source,intent,refine_transition=refine_transition)
    except (UnsupportedBolt,ValueError) as exc:
        report={'source':str(source),'source_sha256':before,'criteria_policy':'smooth_user_intent','user_intent':intent,
                'acceptance':{'accepted':False},'reconstruction':{'status':'unsupported','reason':'unsupported_measured_features','message':str(exc)}}
        output.with_suffix('.evaluation.json').write_text(json.dumps(report,indent=2));return report
    output.with_suffix('.plan.json').write_text(json.dumps({'plan':plan.model_dump(),'evidence':evidence},indent=2))
    shape,operation=construct_bolt(plan,emit,refine_transition=refine_transition,merge_thread_flanks=merge_thread_flanks,smooth_thread_flanks=smooth_thread_flanks)
    from .curve_consistency import prepare_step_representation
    emit('validate','Preparing portable rational CAD with audited parameter curves; surfaces and 3D curves remain unchanged')
    shape,serialization=prepare_step_representation(shape,output.parent)
    operation.update(serialization)
    emit('write_step','Writing portable rational CAD with corrected stored parameter curves')
    if not write_step(shape,str(output)):raise RuntimeError('Intent candidate STEP writer failed')
    output.with_suffix('.construction.json').write_text(json.dumps(operation,indent=2))
    emit('validate','Reimporting complete candidate; measuring original mesh deviation without changing the fidelity flag')
    from .validation import ValidationReuse
    reuse=ValidationReuse() if reuse_validation else None
    from .curve_consistency import read_normalized_step
    normalization=[]
    def reader(path):
        shape,report=read_normalized_step(path,require_exact=False);normalization.append(report);return shape
    validation_timings={};roundtrip=[]
    quality=validate(source,output,tolerance,samples,reuse=reuse,reverse_budget=100000,timings=validation_timings,shape_observer=roundtrip.append,shape_reader=reader)
    quality['validation_performance']=validation_timings
    quality['step_import_normalization']=normalization[0]
    quality['raw_import_exact_curve_on_surface_valid']=normalization[0]['raw_import_exact_curve_on_surface_valid']
    if runtime is not None:runtime['validated_shape']=roundtrip[0]
    emit('topology','Checking source and reconstructed BRep topology')
    quality['topology_audit']={'mesh':stl_audit(source),'step':step_audit(output,shape=roundtrip[0])}
    topo=quality['topology_audit']['step'];src=quality['topology_audit']['mesh']['exact_coordinate_weld']
    checks=quality['acceptance'];checks.pop('zero_builder_fallback',None)
    checks['manifold_step_topology']=topo['free_boundary_edges']==0 and topo['nonmanifold_or_invalid_edge_uses']==0
    checks['exact_curve_on_surface_valid']=topo['exact_curve_on_surface_valid']
    checks['native_curve_on_surface_within_bound']=operation['native_curve_consistency']['within_numerical_bound']
    checks['manifold_source_topology']=src['boundary_edges']==0 and src['nonmanifold_edges']==0 and src['nonmanifold_vertex_links']==0
    checks['source_immutable']=digest(source)==before
    emit('validate','Independently checking output dimensions, helical pitch and lobed blind-recess material')
    features=evaluate_features(source,output,plan,evidence,tolerance,reuse=reuse,shape=roundtrip[0])
    checks['user_dimensions_satisfied']=features['user_dimensions_satisfied']
    checks['thread_feature_evidence_supported']=features['thread_feature_evidence_supported']
    required=[key for key in checks if key not in ('accepted','sampled_fidelity_within_target','exact_curve_on_surface_valid')]
    checks['accepted']=all(checks[key] for key in required)
    quality.update(criteria_policy='smooth_user_intent',required_acceptance_checks=required,user_intent=intent,
                   feature_evidence=features,total_seconds=time.perf_counter()-start,
                   reconstruction={'status':'supported' if checks['accepted'] else 'unsupported','reason':'feature_checks_passed' if checks['accepted'] else 'feature_support_failed',
                                   'message':'Measured smooth features and exact serialized CAD checks satisfy the declared intent criteria. Literal mesh deviation remains a separate reported diagnostic.' if checks['accepted'] else 'A compact candidate was built, but independent source-feature, dimension, topology or exact serialized CAD checks failed.',
                                   'thread_pitch_mm':plan.thread.pitch_mm,'handedness':plan.thread.handedness,'evidence_path':str(output.with_suffix('.plan.json'))})
    quality['representation'].update({'classification':'measured_helical_and_large_feature_reconstruction','fully_recovered_original_CAD_claimed':False})
    quality['representation']['export_conversion']=operation['export_conversion']
    quality['representation']['raw_step_parameter_correspondence_warning']=not normalization[0]['raw_import_exact_curve_on_surface_valid']
    quality['native_curve_consistency']={key:value for key,value in operation['native_curve_consistency'].items() if key!='edge_uses'}
    quality['warnings']=[]
    if not checks['sampled_fidelity_within_target']:quality['warnings'].append('Smooth intent was selected: this inferred reconstruction does not match every STL facet within 0.01 mm. Full bidirectional and per-feature deviations are reported.')
    if not topo['exact_curve_on_surface_valid']:quality['warnings'].append('The strict curve-on-surface diagnostic did not pass. Standard solid and topology checks remain required; inspect the CAD in your target editor before use.')
    if refine_transition:
        quality['surface_refinement']={'experimental':True,'eligible_for_release':False,
                                       'promotion_status':'requires_independent_baseline_comparison',
                                       'legacy_intent_acceptance_is_not_refinement_approval':True}
        quality['warnings'].append('Experimental BRep support refit: existing intent checks do not approve this as an improvement. Independent geometry, boundary, complexity and runtime comparison against the starting BRep is required before promotion.')
    if merge_thread_flanks:
        quality['flank_support_composition']=operation['flank_support_composition']
        if operation['flank_support_composition']['status']!='applied':
            quality['warnings'].append('Flank support composition was not applicable or failed validation. The original valid CAD surfaces were retained; see the operation report.')
    output.with_suffix('.evaluation.json').write_text(json.dumps(quality,indent=2));return quality
