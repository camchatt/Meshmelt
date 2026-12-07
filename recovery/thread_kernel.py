"""Typed, deterministic OCCT helical-thread construction, independent of inference.

Copyright 2021 Gumyr. Adapted in 2026 for typed OCCT-only operations from
cq_warehouse Thread.make_thread_faces (Apache-2.0): four helical boundary
edges joined by ruled faces. Modified implementation, tests and audit checks.
Reference: https://github.com/gumyr/cq_warehouse/blob/main/src/cq_warehouse/thread.py
License: Apache-2.0; full text in THREAD-APACHE-2.0.txt. No standard fastener
dimensions are substituted for the explicit profile in this plan.
"""
from __future__ import annotations
import math
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field,model_validator


class ThreadPlan(BaseModel):
    model_config=ConfigDict(extra='forbid',frozen=True,allow_inf_nan=False)
    operation:Literal['sweep_helical_profile']='sweep_helical_profile'
    root_radius_mm:float=Field(gt=0)
    crest_radius_mm:float=Field(gt=0)
    pitch_mm:float=Field(gt=0)
    length_mm:float=Field(gt=0)
    root_width_mm:float=Field(gt=0)
    crest_width_mm:float=Field(ge=0)
    crest_offset_mm:float=0
    handedness:Literal['right','left']='right'
    start_count:Literal[1]=1
    end_finish:Literal['square']='square'
    origin_mm:tuple[float,float,float]=(0,0,0)
    axis_direction:tuple[float,float,float]=(0,0,1)
    radial_direction:tuple[float,float,float]=(1,0,0)
    phase_radians:float=0
    profile_points_mm:tuple[tuple[float,float],...]|None=None

    @model_validator(mode='after')
    def validate_geometry(self):
        if self.crest_radius_mm<=self.root_radius_mm:raise ValueError('crest must exceed root radius')
        if not self.crest_width_mm<self.root_width_mm<self.pitch_mm:raise ValueError('require crest width < root width < pitch')
        if abs(self.crest_offset_mm)>(self.root_width_mm-self.crest_width_mm)/2:raise ValueError('crest lies outside thread root width')
        if self.length_mm/self.pitch_mm>50:raise ValueError('at most 50 turns per bounded operation')
        if self.profile_points_mm is not None:
            points=self.profile_points_mm
            if not 3<=len(points)<=32:raise ValueError('profile requires 3–32 measured control points')
            if any(b[0]<=a[0] for a,b in zip(points,points[1:])):raise ValueError('profile axial coordinates must increase')
            if points[-1][0]-points[0][0]>=self.pitch_mm:raise ValueError('profile must leave a root gap between turns')
            if any(r<self.root_radius_mm-1e-6 or r>self.crest_radius_mm+1e-6 for z,r in points):raise ValueError('profile exceeds its radial bounds')
            if abs(points[0][1]-self.root_radius_mm)>1e-6 or abs(points[-1][1]-self.root_radius_mm)>1e-6:raise ValueError('profile endpoints must meet root')
        import numpy as np
        a,u=np.array(self.axis_direction),np.array(self.radial_direction)
        if not np.isfinite([*self.origin_mm,*a,*u,self.phase_radians]).all():raise ValueError('placement must be finite')
        if abs(np.linalg.norm(a)-1)>1e-6 or abs(np.linalg.norm(u)-1)>1e-6 or abs(a@u)>1e-6:raise ValueError('axis and radial directions must be orthonormal')
        return self


def inspect_material(shape,sample_z=2.25,interior_radius=3.5):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopoDS import TopoDS
    from .occ_tools import solid_checks
    props=GProp_GProps();BRepGProp.VolumeProperties_s(shape,props)
    adaptive=GProp_GProps();BRepGProp.VolumeProperties_s(shape,adaptive,1e-8)
    explorer=TopExp_Explorer(shape,TopAbs_SOLID)
    classified=TopoDS.Solid_s(explorer.Current()) if explorer.More() else shape
    classifier=BRepClass3d_SolidClassifier(classified);classifier.PerformInfinitePoint(1e-7)
    infinity=str(classifier.State())
    points={}
    for name,point in [('core_center',(0,0,sample_z)),('root_interior',(interior_radius,0,sample_z)),('far_outside',(20,0,sample_z))]:
        classifier.Perform(gp_Pnt(*point),1e-7);points[name]=str(classifier.State())
    bounds=Bnd_Box();BRepBndLib.AddOptimal_s(shape,bounds,False,False)
    return {**solid_checks(shape),'signed_volume':props.Mass(),'adaptive_volume':adaptive.Mass(),'orientation':str(shape.Orientation()),'infinity':infinity,'occupancy':points,'bounds':bounds.Get()}


def construct_thread(plan:ThreadPlan):
    from OCP.gp import gp_Ax3,gp_Pnt,gp_Dir,gp_Pnt2d,gp_Dir2d
    from OCP.Geom import Geom_CylindricalSurface
    from OCP.Geom2d import Geom2d_Line
    from OCP.GCE2d import GCE2d_MakeSegment
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakePolygon,BRepBuilderAPI_MakeFace,BRepBuilderAPI_Sewing,BRepBuilderAPI_MakeSolid
    from OCP.BRepLib import BRepLib
    from OCP.BRepFill import BRepFill
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse,BRepAlgoAPI_Common
    from OCP.TopoDS import TopoDS
    from OCP.ShapeFix import ShapeFix_Solid
    from .occ_tools import solid_checks
    if not isinstance(plan,ThreadPlan):raise TypeError('validated ThreadPlan required')
    lead=plan.pitch_mm;overshoot=math.sqrt(2)*lead;start=-overshoot;height=plan.length_mm+2*overshoot
    sign=1 if plan.handedness=='right' else -1
    start_angle=sign*2*math.pi*start/lead
    overlap=min(.1,plan.root_radius_mm*.1)
    root=plan.root_radius_mm-overlap;crest=plan.crest_radius_mm
    points=[(root,start-plan.root_width_mm/2),(plan.root_radius_mm,start-plan.root_width_mm/2),
            (crest,start+plan.crest_offset_mm-plan.crest_width_mm/2),(crest,start+plan.crest_offset_mm+plan.crest_width_mm/2),
            (plan.root_radius_mm,start+plan.root_width_mm/2),(root,start+plan.root_width_mm/2)]
    if plan.profile_points_mm is not None:
        points=[(root,start+plan.profile_points_mm[0][0])]+[(r,start+z) for z,r in plan.profile_points_mm]+[(root,start+plan.profile_points_mm[-1][0])]
    # Explicit ruled faces between native helix edges avoid the
    # unstable trihedron/profile placement of a generic pipe-shell sweep.
    edges=[]
    for radius,z0 in points:
        surface=Geom_CylindricalSurface(gp_Ax3(gp_Pnt(0,0,z0),gp_Dir(0,0,1)),radius)
        line=Geom2d_Line(gp_Pnt2d(start_angle,0),gp_Dir2d(sign*2*math.pi,lead))
        segment=GCE2d_MakeSegment(line.Value(0),line.Value(height/lead*math.hypot(2*math.pi,lead))).Value()
        edge=BRepBuilderAPI_MakeEdge(segment,surface).Edge()
        BRepLib.BuildCurves3d_s(edge,1e-7,MaxSegment=2000)
        edges.append(edge)
    sewing=BRepBuilderAPI_Sewing(1e-6)
    for i in range(len(edges)):sewing.Add(BRepFill.Face_s(edges[i],edges[(i+1)%len(edges)]))
    for end in (0,1):
        angle=start_angle+sign*2*math.pi*height/lead*end;polygon=BRepBuilderAPI_MakePolygon()
        for radius,z0 in points:polygon.Add(gp_Pnt(radius*math.cos(angle),radius*math.sin(angle),z0+height*end))
        polygon.Close();sewing.Add(BRepBuilderAPI_MakeFace(polygon.Wire()).Face())
    sewing.Perform()
    rib=ShapeFix_Solid().SolidFromShell(TopoDS.Shell_s(sewing.SewedShape()))
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_OUT
    classifier=BRepClass3d_SolidClassifier(rib);classifier.PerformInfinitePoint(1e-7)
    if classifier.State()!=TopAbs_OUT:rib.Reverse()
    core=BRepPrimAPI_MakeCylinder(plan.root_radius_mm,plan.length_mm).Shape()
    union=BRepAlgoAPI_Fuse(core,rib)
    union.Build()
    if not union.IsDone():raise RuntimeError('OCCT thread/core union failed')
    clip=BRepPrimAPI_MakeCylinder(plan.crest_radius_mm+1,plan.length_mm).Shape()
    trimmed=BRepAlgoAPI_Common(union.Shape(),clip);trimmed.Build()
    if not trimmed.IsDone():raise RuntimeError('OCCT square-end trimming failed')
    shape=trimmed.Shape();checks=solid_checks(shape)
    if not checks['valid'] or not checks['closed_solid'] or checks['solids']!=1:raise RuntimeError(f'Invalid reconstructed thread: {checks}')
    if checks['volume']<math.pi*plan.root_radius_mm**2*plan.length_mm*(1-1e-6):raise RuntimeError(f'Kernel union did not preserve the solid thread core: core={inspect_material(core)}, rib={inspect_material(rib)}, union={inspect_material(union.Shape())}, trimmed={inspect_material(shape)}')
    if checks['volume']>math.pi*plan.crest_radius_mm**2*plan.length_mm*(1+1e-6):raise RuntimeError('Thread exceeds its major-radius volume envelope')
    material=inspect_material(shape,plan.length_mm/2,plan.root_radius_mm*.7)
    if material['occupancy']['core_center']!='TopAbs_State.TopAbs_IN':raise RuntimeError('Thread is missing its central material')
    import numpy as np
    from OCP.gp import gp_Trsf
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    axis=np.asarray(plan.axis_direction);u=np.asarray(plan.radial_direction)
    radial=u*math.cos(plan.phase_radians)+np.cross(axis,u)*math.sin(plan.phase_radians)
    transform=gp_Trsf();transform.SetDisplacement(gp_Ax3(),gp_Ax3(gp_Pnt(*plan.origin_mm),gp_Dir(*axis),gp_Dir(*radial)))
    shape=BRepBuilderAPI_Transform(shape,transform,True).Shape()
    return shape,{'operation':plan.model_dump(),'core_overlap_mm':overlap,'overshoot_mm':overshoot,'overshoot_phase_compensation_radians':start_angle,'kernel_checks':checks,
                  'source_geometry_modified':False,'standard_thread_assumed':False}
