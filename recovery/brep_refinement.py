"""Experimental BRep transition refit; not the default converter path.

Retains the established measured-bolt assembly while testing a different
support representation and explicit boundary correspondence. See the BRep
support consolidation record for rejected specimen results.
"""
from pathlib import Path
import json, math
import numpy as np
from .bolt_recovery import BoltPlan, UnsupportedBolt
from .thread_kernel import construct_thread

def construct_refined_bolt(plan:BoltPlan,progress=None,diagnostic_directory=None):
    from OCP.gp import gp_Ax2,gp_Ax3,gp_Pnt,gp_Dir,gp_Vec,gp_Trsf
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder,BRepPrimAPI_MakeCone,BRepPrimAPI_MakePrism
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse,BRepAlgoAPI_Cut,BRepAlgoAPI_Common
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeFace,BRepBuilderAPI_Transform
    from OCP.GeomAPI import GeomAPI_Interpolate
    from OCP.TColgp import TColgp_HArray1OfPnt
    from .section_loft import SectionLoftPlan,construct_section_loft,correspond_periodic_sections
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
    # Restrict the tip Boolean to the component it can modify. Intersecting a
    # distant continuous loft needlessly asks OCCT to solve complex surfaces.
    tip_height=(plan.head_radius_mm+1-plan.tip_radius_mm)/plan.tip_cone_slope
    if not 0<tip_height<plan.thread.length_mm:
        raise UnsupportedBolt('Tip envelope overlaps the measured transition region')
    tip=cone(plan.tip_radius_mm,plan.head_radius_mm+1,0,tip_height)
    tip=boolean(BRepAlgoAPI_Fuse,tip,cylinder(plan.head_radius_mm+1,tip_height,plan.overall_length_mm+1-tip_height))
    shaft=boolean(BRepAlgoAPI_Common,shaft,tip)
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
    section_curves=[]
    for zz,xy in plan.runout_sections_mm[1:]:
        array=TColgp_HArray1OfPnt(1,len(xy))
        for i,(x,y) in enumerate(xy,1):array.SetValue(i,gp_Pnt(x,y,zz))
        curve=GeomAPI_Interpolate(array,True,1e-6);curve.Perform()
        if not curve.IsDone():raise RuntimeError('Runout section interpolation failed')
        section_curves.append(curve.Curve())
    end_wire=BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(0,0,plan.head_bottom_mm),gp_Dir(0,0,1)),plan.thread.crest_radius_mm)).Edge()).Wire()
    from OCP.Geom import Geom_Circle
    section_curves.append(Geom_Circle(gp_Circ(gp_Ax2(gp_Pnt(0,0,plan.head_bottom_mm),gp_Dir(0,0,1)),plan.thread.crest_radius_mm)))
    section_wires,correspondence=correspond_periodic_sections(start_wire,section_curves)
    emit('build','Lofting continuous measured thread-end sections from exact CAD boundary')
    runout,runout_log=construct_section_loft(section_wires,SectionLoftPlan(align_compatible_edges=False))
    runout_log['boundary_correspondence']=correspondence
    if diagnostic_directory is not None:
        diagnostic_directory=Path(diagnostic_directory);diagnostic_directory.mkdir(parents=True,exist_ok=True)
        BRepTools.Write_s(runout,str(diagnostic_directory/'runout.brep'))
        (diagnostic_directory/'runout.json').write_text(json.dumps(runout_log,indent=2),encoding='utf-8')
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    upper_bounds=Bnd_Box();BRepBndLib.AddOptimal_s(runout,upper_bounds,False,False)
    x0,y0,z0,x1,y1,z1=upper_bounds.Get()
    upper_radius_bound=math.hypot(max(abs(x0),abs(x1)),max(abs(y0),abs(y1)))
    if z0<tip_height or upper_radius_bound>plan.head_radius_mm+1 or plan.head_top_radius_mm>plan.head_radius_mm+1:
        raise UnsupportedBolt(f'Unclipped upper geometry exceeds the proven tip-envelope containment bound: bounds={upper_bounds.Get()}, radial_box_bound={upper_radius_bound}, tip_height={tip_height}')
    runout_log['tip_boolean_scope']={'component':'shaft_only','upper_region_contained':True,
                                    'upper_radial_box_bound_mm':upper_radius_bound,'envelope_radius_mm':plan.head_radius_mm+1}
    head=cylinder(plan.head_radius_mm,plan.head_bottom_mm,plan.head_chamfer_start_mm-plan.head_bottom_mm)
    chamfer=cone(plan.head_radius_mm,plan.head_top_radius_mm,plan.head_chamfer_start_mm,plan.overall_length_mm-plan.head_chamfer_start_mm)
    head=boolean(BRepAlgoAPI_Fuse,head,chamfer)
    head_cap=next(f for f in faces_of(head) if cap_at(f,plan.head_bottom_mm))
    annulus=BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0,0,plan.head_bottom_mm),gp_Dir(0,0,1)),BRepTools.OuterWire_s(head_cap),True)
    annulus.Add(TopoDS.Wire_s(end_wire.Reversed()))
    sewing=BRepBuilderAPI_Sewing(2e-6)
    for face in faces_of(shaft):
        if not cap_at(face,plan.thread.length_mm):sewing.Add(face)
    for face in faces_of(runout):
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
    basis=np.array(plan.basis);transform=gp_Trsf()
    transform.SetDisplacement(gp_Ax3(),gp_Ax3(gp_Pnt(*plan.origin_mm),gp_Dir(*basis[:,2]),gp_Dir(*basis[:,0])))
    result=BRepBuilderAPI_Transform(result,transform,True).Shape()
    return result,{'plan':plan.model_dump(),'thread_operation':thread_log,'section_loft_operation':runout_log,'kernel_checks':checks}
