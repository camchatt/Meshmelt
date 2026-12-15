"""Independent CAD edit probes for release validation, never an acceptance shortcut.

The exported STEP is reimported independently. New Boolean features are built
from explicit dimensions. Paired-CAD truth supplies independent expected edit
volumes/bounds; source feature history is neither inferred nor claimed.
"""
from pathlib import Path
import json,time
import numpy as np
from .occ_tools import read_step,faces_of,edges_of,face_info,solid_checks,bbox_diag
from .topology_audit import step_audit


def _volume(shape):
    from OCP.GProp import GProp_GProps
    from OCP.BRepGProp import BRepGProp
    props=GProp_GProps();BRepGProp.VolumeProperties_s(shape,props,1e-12)
    return float(props.Mass())


def _precise_bounds(shape):
    """Comparable geometry bounds, independent of analytic/control-hull form."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert
    from OCP.BRepBndLib import BRepBndLib
    from OCP.Bnd import Bnd_Box
    rational=BRepBuilderAPI_NurbsConvert(shape,True).Shape()
    box=Bnd_Box();BRepBndLib.AddOptimal_s(rational,box,False,False)
    return np.asarray(box.Get(),dtype=float).reshape(2,3)


def planar_edit_anchor(shape):
    from OCP.BRepAdaptor import BRepAdaptor_Surface,BRepAdaptor_Curve
    from OCP.BRepTools import BRepTools
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.TopAbs import TopAbs_IN,TopAbs_REVERSED
    from OCP.gp import gp_Pnt2d
    from OCP.GeomAPI import GeomAPI_ProjectPointOnCurve
    from OCP.BRep import BRep_Tool
    candidates=[]
    for face in faces_of(shape):
        info=face_info(face)
        if info['type']!='plane':continue
        adaptor=BRepAdaptor_Surface(face);plane=adaptor.Plane();normal=plane.Axis().Direction()
        n=np.array([normal.X(),normal.Y(),normal.Z()])
        if face.Orientation()==TopAbs_REVERSED:n=-n
        candidates.append((info['area'],face,n,plane))
    candidates.sort(key=lambda item:item[0],reverse=True)
    upward=[item for item in candidates if item[2][2]>.5]
    candidates=(upward or candidates)[:4]
    best=None
    for _,face,normal,plane in candidates:
        u0,u1,v0,v1=BRepTools.UVBounds_s(face);surface=BRepAdaptor_Surface(face)
        boundaries=[]
        for edge in edges_of(face):
            if BRep_Tool.Degenerated_s(edge):continue
            curve=BRepAdaptor_Curve(edge)
            boundaries.append((BRep_Tool.Curve_s(edge,0.,0.),curve.FirstParameter(),curve.LastParameter()))
        for a in (.05,.1,.2,.35,.5,.65,.8,.9,.95):
            for b in (.05,.1,.2,.35,.5,.65,.8,.9,.95):
                u=u0+a*(u1-u0);v=v0+b*(v1-v0)
                if BRepClass_FaceClassifier(face,gp_Pnt2d(u,v),1e-7).State()!=TopAbs_IN:continue
                point=surface.Value(u,v);distances=[]
                for curve,start,end in boundaries:
                    projector=GeomAPI_ProjectPointOnCurve(point,curve,start,end)
                    if projector.NbPoints():distances.append(projector.LowerDistance())
                clearance=min(distances or [0.])
                if best is None or clearance>best['clearance_mm']:
                    x=plane.XAxis().Direction()
                    best={'point_mm':np.array([point.X(),point.Y(),point.Z()]),'normal':normal,
                          'x_direction':np.array([x.X(),x.Y(),x.Z()]),'clearance_mm':clearance}
    if best is None or best['clearance_mm']<.3:raise ValueError('No planar interior supports the declared bounded edit probes')
    return best


def edit_tools(shape):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder,BRepPrimAPI_MakeBox
    from OCP.gp import gp_Ax2,gp_Pnt,gp_Dir
    anchor=planar_edit_anchor(shape);point=anchor['point_mm'];normal=anchor['normal'];xd=anchor['x_direction'];yd=np.cross(normal,xd)
    radius=min(1.5,anchor['clearance_mm']*.2);depth=min(2.,bbox_diag(shape)[0]*.1);height=3.
    def p(value):return gp_Pnt(*map(float,value))
    def d(value):return gp_Dir(*map(float,value))
    drill=BRepPrimAPI_MakeCylinder(gp_Ax2(p(point+normal),d(-normal)),radius,bbox_diag(shape)[0]+2).Shape()
    boss=BRepPrimAPI_MakeCylinder(gp_Ax2(p(point-.25*normal),d(normal)),radius,height+.25).Shape()
    origin=point-normal*depth-xd*radius-yd*radius*.7
    pocket=BRepPrimAPI_MakeBox(gp_Ax2(p(origin),d(normal),d(xd)),2*radius,1.4*radius,depth+1.).Shape()
    metadata={key:value.tolist() if hasattr(value,'tolist') else value for key,value in anchor.items()}
    metadata.update(radius_mm=radius,pocket_depth_mm=depth,boss_height_mm=height)
    return [('drill','cut',drill,radius),('add_boss','fuse',boss,radius),('cut_pocket','cut',pocket,None)],metadata


def _rebuild_parameters_only_if_invalid(shape):
    """Do not rewrite an already exact-valid native result.

    Forced SameParameter can lower existing edge tolerances to Confusion while
    retaining their curve/support gaps, invalidating unchanged carried faces.
    """
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepLib import BRepLib
    if BRepCheck_Analyzer(shape).IsValid() and BRepCheck_Analyzer(shape,True,True,True).IsValid():
        return False
    BRepLib.SameParameter_s(shape,1e-9,True)
    return True


def apply_edit(shape,tool,kind):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut,BRepAlgoAPI_Fuse
    from OCP.BRepLib import BRepLib
    from OCP.BRep import BRep_Tool
    operation=(BRepAlgoAPI_Cut if kind=='cut' else BRepAlgoAPI_Fuse)(shape,tool);operation.Build()
    if not operation.IsDone():raise RuntimeError('Native '+kind+' operation failed')
    result=operation.Shape()
    # Native Boolean operations can leave stale parameter correspondence flags.
    # Recompute them without increasing Boolean or joining tolerances.
    original_faces=faces_of(result);original_edges=edges_of(result)
    surfaces=[BRep_Tool.Surface_s(face) for face in original_faces]
    curves=[BRep_Tool.Curve_s(edge,0.,0.) for edge in original_edges]
    _rebuild_parameters_only_if_invalid(result)
    if any(old!=BRep_Tool.Surface_s(face) for old,face in zip(surfaces,original_faces)):
        raise RuntimeError('Parameter rebuild changed a support surface')
    if any(old!=BRep_Tool.Curve_s(edge,0.,0.) for old,edge in zip(curves,original_edges)):
        raise RuntimeError('Parameter rebuild changed a 3D boundary curve')
    return result


class _ExactFaceDistanceIndex:
    """Exact subset-face upper bounds, with exhaustive fallback on every miss.

    A distance to any target face is >= distance to the complete target BRep.
    Passing the same bound on a subset therefore cannot weaken the check.
    Centroid indexing is only an accelerator; unsuccessful candidates always
    fall back to the complete target, with one reusable native target index.
    """
    def __init__(self,target):
        from OCP.BRepBndLib import BRepBndLib
        from OCP.Bnd import Bnd_Box
        from scipy.spatial import cKDTree
        self.target=target;self.faces=faces_of(target);self.engines={};self.whole=None;self.fallback_queries=0
        centres=[];self.ids=[]
        for i,face in enumerate(self.faces):
            box=Bnd_Box();BRepBndLib.Add_s(face,box,False)
            if box.IsVoid():continue
            values=np.asarray(box.Get(),float).reshape(2,3)
            centre=values.mean(axis=0)
            if np.isfinite(centre).all():centres.append(centre);self.ids.append(i)
        self.tree=cKDTree(centres) if centres else None

    def distance(self,point,coordinates,bound=1e-7):
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        if self.tree is not None:
            _,indices=self.tree.query(coordinates,k=min(8,len(self.ids)))
            for index in np.atleast_1d(indices):
                fi=self.ids[int(index)]
                try:
                    engine=self.engines.get(fi)
                    if engine is None:
                        engine=BRepExtrema_DistShapeShape();engine.LoadS2(self.faces[fi]);self.engines[fi]=engine
                    engine.LoadS1(point);engine.Perform()
                    if engine.IsDone():
                        value=float(engine.Value())
                        if np.isfinite(value) and value<=bound:return value
                except Exception:
                    # A target-face accelerator failure never skips a site.
                    # The full BRep query below remains authoritative.
                    continue
        self.fallback_queries+=1
        if self.whole is None:self.whole=BRepExtrema_DistShapeShape();self.whole.LoadS2(self.target)
        self.whole.LoadS1(point);self.whole.Perform()
        if not self.whole.IsDone() or not np.isfinite(self.whole.Value()):raise RuntimeError('Exact full CAD distance check failed')
        return float(self.whole.Value())


def _rational_geometry_evidence(before, after):
    """Compare exact rational representations without hull-box or quadrature artifacts.

    Surface sites are an additional sampled check, not a global distance proof.
    OCCT's exact NurbsConvert supplies the representation equivalence; retained
    bounds/volume limits and a final raw exact check guard its serialization.
    """
    from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert, BRepBuilderAPI_MakeVertex
    from OCP.BRepBndLib import BRepBndLib
    from OCP.Bnd import Bnd_Box
    from OCP.GProp import GProp_GProps
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON
    from OCP.gp import gp_Pnt2d
    def bounds(shape):
        # AddOptimal still has representation-dependent numerical padding.
        # Put both private copies in the same exact rational representation.
        rational = BRepBuilderAPI_NurbsConvert(shape, True).Shape()
        box = Bnd_Box(); BRepBndLib.AddOptimal_s(rational, box, False, False)
        return np.array(box.Get())
    def volume(shape):
        properties = GProp_GProps()
        BRepGProp.VolumeProperties_s(shape, properties, 1e-12)
        return abs(properties.Mass())
    delta = float(np.max(abs(bounds(before)-bounds(after))))
    original_volume = volume(before); volume_delta = abs(original_volume-volume(after))
    if delta > 1e-7 or volume_delta > max(1e-7, original_volume*1e-10):
        raise RuntimeError('Rational edit representation changed measured 3D geometry')
    directions = []
    for source, target in ((before, after), (after, before)):
        distances = [];target_index=_ExactFaceDistanceIndex(target)
        for face in faces_of(source):
            surface = BRepAdaptor_Surface(face)
            u0,u1,v0,v1 = BRepTools.UVBounds_s(face)
            for u in np.linspace(u0,u1,9):
                for v in np.linspace(v0,v1,9):
                    if BRepClass_FaceClassifier(face,gp_Pnt2d(u,v),1e-9).State() not in (TopAbs_IN,TopAbs_ON):
                        continue
                    location=surface.Value(u,v);point=BRepBuilderAPI_MakeVertex(location).Vertex()
                    distances.append(target_index.distance(point,[location.X(),location.Y(),location.Z()]))
        if not distances or max(distances)>1e-7:
            raise RuntimeError('Rational edit representation changed sampled CAD geometry')
        directions.append({'sites':len(distances),'max_distance_mm':max(distances),'exact_distance_method':'Cached exact target-face upper bound; full-BRep fallback on miss','full_brep_fallback_queries':target_index.fallback_queries})
    return {'bbox_change_mm':delta,'volume_change_mm3':volume_delta,
            'bbox_method':'AddOptimal without triangulation or shape tolerances on exact rational copies',
            'volume_relative_integration_epsilon':1e-12,
            'bidirectional_trimmed_surface_to_brep':directions,
            'distance_bound_mm':1e-7,'sampling_limitation':'Deterministic trimmed UV sites, not a global Hausdorff proof'}


def _native_planar_representation(shape):
    """Private rational-to-plane support conversion; 3D curves/tolerances unchanged."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRep import BRep_Tool,BRep_Builder
    from OCP.BRepAdaptor import BRepAdaptor_Surface,BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_BSplineSurface
    from OCP.GeomAPI import GeomAPI
    from OCP.GeomProjLib import GeomProjLib
    from OCP.Geom import Geom_Plane
    from OCP.gp import gp_Pln,gp_Ax3,gp_Pnt,gp_Dir
    from OCP.TopLoc import TopLoc_Location
    from OCP.BRepCheck import BRepCheck_Analyzer,BRepCheck_NoError
    from .curve_consistency import curve_consistency
    result=BRepBuilderAPI_Copy(shape,False,False).Shape()
    faces=faces_of(result);edges=edges_of(result)
    curves=[BRep_Tool.Curve_s(e,0.,0.) for e in edges]
    tolerances=[BRep_Tool.Tolerance_s(e) for e in edges+faces]
    check=BRepCheck_Analyzer(result,True,True,True);builder=BRep_Builder();replaced=[];projected=[]
    def xyz(point):return np.array([point.X(),point.Y(),point.Z()])
    for fi,face in enumerate(faces):
        surface=BRepAdaptor_Surface(face);plane=None
        if surface.GetType()==GeomAbs_BSplineSurface:
            bs=surface.BSpline()
            if (bs.UDegree()==bs.VDegree()==1 and bs.NbUPoles()==bs.NbVPoles()==2
                    and not bs.IsURational() and not bs.IsVRational()):
                poles=np.array([xyz(bs.Pole(i,j)) for i in (1,2) for j in (1,2)])
                origin=poles.mean(0);_,singular,axes=np.linalg.svd(poles-origin)
                u0,u1,v0,v1=bs.Bounds()
                du=xyz(surface.Value(u1,v0))-xyz(surface.Value(u0,v0))
                dv=xyz(surface.Value(u0,v1))-xyz(surface.Value(u0,v0));cross=np.cross(du,dv)
                affine_error=np.linalg.norm(poles[3]-poles[2]-poles[1]+poles[0])
                if singular[1]>1e-9 and np.max(abs((poles-origin)@axes[-1]))<=1e-9 and affine_error<=1e-9 and np.linalg.norm(cross)>1e-12:
                    plane=gp_Pln(gp_Ax3(gp_Pnt(*origin),gp_Dir(*(cross/np.linalg.norm(cross))),gp_Dir(*(du/np.linalg.norm(du)))))
        pending=[]
        for ei,edge in enumerate(edges_of(face)):
            if BRep_Tool.Degenerated_s(edge):continue
            curve=BRepAdaptor_Curve(edge);geometry=BRep_Tool.Curve_s(edge,0.,0.)
            if plane is not None:parameter=GeomAPI.To2d_s(geometry,plane)
            elif any(status!=BRepCheck_NoError for status in check.Result(edge).StatusOnShape(face)):
                if BRep_Tool.IsClosed_s(edge,face):raise RuntimeError('Native-plane export cannot repair a periodic seam')
                parameter=GeomProjLib.Curve2d_s(geometry,curve.FirstParameter(),curve.LastParameter(),BRep_Tool.Surface_s(face),1e-9)
                projected.append({'face':fi,'edge_use':ei})
            else:continue
            if parameter is None:raise RuntimeError('Native-plane parameter conversion failed')
            pending.append((edge,parameter,curve.FirstParameter(),curve.LastParameter()))
        if plane is not None:
            builder.UpdateFace(face,Geom_Plane(plane),TopLoc_Location(),BRep_Tool.Tolerance_s(face));replaced.append(fi)
        for edge,parameter,start,end in pending:
            builder.UpdateEdge(edge,parameter,face,BRep_Tool.Tolerance_s(edge));builder.Range(edge,face,start,end)
    same_curves=all(curve==BRep_Tool.Curve_s(edge,0.,0.) for curve,edge in zip(curves,edges))
    same_tolerances=tolerances==[BRep_Tool.Tolerance_s(e) for e in edges+faces]
    audit=curve_consistency(result)
    if not replaced or not same_curves or not same_tolerances or not audit['within_numerical_bound'] or not BRepCheck_Analyzer(result,True,True,True).IsValid():
        raise RuntimeError('Native-plane representation failed unchanged-geometry/tolerance or exact-validity guards')
    return result,{'planar_faces':replaced,'projected_nonplanar_edge_uses':projected,
        'same_3d_curve_handles':same_curves,'unchanged_edge_and_face_tolerances':same_tolerances,
        'native_curve_consistency':audit,'planarity_and_affinity_bound_mm':1e-9}


def checked_edit_export(shape,path,*,require_exact=True):
    """Serialize CAD with ordinary validity; optionally require the exact diagnostic."""
    from mesh2cad.brep import write_step
    from OCP.BRepCheck import BRepCheck_Analyzer
    from .curve_consistency import read_normalized_step
    import shutil
    if not BRepCheck_Analyzer(shape).IsValid():raise RuntimeError('Original edit is not ordinarily valid')
    if not write_step(shape,str(path),tolerance=1e-7):raise RuntimeError('Edited STEP export failed')
    imported=read_step(path);initial=bool(BRepCheck_Analyzer(imported,True,True,True).IsValid())
    report={'initial_raw_exact_valid':initial,'parameter_projection':None,'strict_exact_required':require_exact}
    if not require_exact:
        if not BRepCheck_Analyzer(imported,True,True,False).IsValid():raise RuntimeError('Serialized CAD failed ordinary geometry validity')
        report['final_raw_exact_valid']=initial
        return imported,report
    if not initial:
        projected,normalization=read_normalized_step(path,bound_mm=1e-6)
        previous=path.with_name(path.stem+'-before-parameter-projection.step');shutil.copyfile(path,previous)
        if not write_step(projected,str(path),tolerance=1e-7):raise RuntimeError('Projected edited STEP export failed')
        imported=read_step(path);report['parameter_projection']=normalization
    report['final_raw_exact_valid']=bool(BRepCheck_Analyzer(imported,True,True,True).IsValid())
    if not report['final_raw_exact_valid']:
        # An alternative exact rational representation avoids the old OCCT
        # reader's coarse reapproximation of some analytic parameter curves.
        # This is an edit-file serializer fallback, never a source acceptance shortcut.
        from .curve_consistency import prepare_step_representation
        prior=path.with_name(path.stem+'-before-rational-representation.step');shutil.copyfile(path,prior)
        before_rational=imported
        rational,conversion=prepare_step_representation(imported,path.parent)
        geometry=_rational_geometry_evidence(shape,rational)
        if not write_step(rational,str(path),tolerance=1e-7):raise RuntimeError('Rational edit STEP export failed')
        imported=read_step(path)
        final_geometry=_rational_geometry_evidence(shape,imported)
        report['rational_export']={'conversion':conversion,**geometry,'final_raw_geometry':final_geometry}
        report['final_raw_exact_valid']=bool(BRepCheck_Analyzer(imported,True,True,True).IsValid())
    if not report['final_raw_exact_valid']:
        prior=path.with_name(path.stem+'-before-native-planar-representation.step');shutil.copyfile(path,prior)
        previous=imported
        planar,conversion=_native_planar_representation(previous)
        # Compare with the original edit, not a failed intermediate whose
        # inconsistent pcurves can perturb the trimmed-surface volume integral.
        geometry=_rational_geometry_evidence(shape,planar)
        if not write_step(planar,str(path),tolerance=1e-7):raise RuntimeError('Native-plane edit STEP export failed')
        imported=read_step(path)
        final_geometry=_rational_geometry_evidence(shape,imported)
        from .curve_consistency import curve_consistency
        final_audit=curve_consistency(imported)
        report['native_planar_export']={'conversion':conversion,'geometry_baseline':'original unexported edit',
            'intermediate_volume_difference_mm3':abs(_volume(previous)-_volume(planar)),'geometry':geometry,
            'final_raw_geometry':final_geometry,'final_raw_curve_consistency':final_audit}
        report['final_raw_exact_valid']=bool(BRepCheck_Analyzer(imported,True,True,True).IsValid())
        if not report['final_raw_exact_valid'] or not final_audit['within_numerical_bound']:
            raise RuntimeError('Native-plane edited STEP failed fresh raw exact or consistency checks')
    return imported,report


def reference_fillet(shape,radius=.3):
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Line
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
    from OCP.BRepCheck import BRepCheck_Analyzer
    options=[]
    for edge in edges_of(shape):
        curve=BRepAdaptor_Curve(edge)
        if curve.GetType()!=GeomAbs_Line:continue
        a=curve.Value(curve.FirstParameter());b=curve.Value(curve.LastParameter())
        points=np.array([[a.X(),a.Y(),a.Z()],[b.X(),b.Y(),b.Z()]])
        options.append((a.Distance(b),tuple(points.mean(0)),edge,points))
    options.sort(key=lambda item:(-item[0],item[1]))
    for _,_,edge,points in options[:16]:
        try:
            operation=BRepFilletAPI_MakeFillet(shape);operation.Add(radius,edge);operation.Build()
            if operation.IsDone() and BRepCheck_Analyzer(operation.Shape()).IsValid() and abs(_volume(operation.Shape())-_volume(shape))>1e-7:
                return operation.Shape(),points
        except Exception:continue
    raise ValueError('Paired reference has no supported declared-radius straight-edge fillet in the frozen selection budget')


def match_straight_edge(shape,points):
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Line
    matches=[]
    for edge in edges_of(shape):
        curve=BRepAdaptor_Curve(edge)
        if curve.GetType()!=GeomAbs_Line:continue
        a=curve.Value(curve.FirstParameter());b=curve.Value(curve.LastParameter())
        q=np.array([[a.X(),a.Y(),a.Z()],[b.X(),b.Y(),b.Z()]])
        error=min(float(np.linalg.norm(q-points,axis=1).max()),float(np.linalg.norm(q[::-1]-points,axis=1).max()))
        if error<=.01:matches.append((error,edge))
    if not matches:raise ValueError('Candidate has no matching unsplit reference edge for the declared fillet')
    return min(matches,key=lambda item:item[0])[1]


def cylindrical_radius_evidence(shape,origin,axis,radius):
    """Measure the declared cylinder on analytic or exact rational CAD supports."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.TopAbs import TopAbs_IN,TopAbs_ON
    from OCP.gp import gp_Pnt2d
    axis=np.asarray(axis,float);axis/=np.linalg.norm(axis);origin=np.asarray(origin,float)
    for face in faces_of(shape):
        surf=BRepAdaptor_Surface(face);u0,u1,v0,v1=BRepTools.UVBounds_s(face);points=[]
        for a in (.1,.3,.5,.7,.9):
            for b in (.1,.3,.5,.7,.9):
                u=u0+a*(u1-u0);v=v0+b*(v1-v0)
                if BRepClass_FaceClassifier(face,gp_Pnt2d(u,v),1e-7).State() not in (TopAbs_IN,TopAbs_ON):continue
                p=surf.Value(u,v);points.append([p.X(),p.Y(),p.Z()])
        if len(points)<5:continue
        relative=np.asarray(points)-origin;axial=relative@axis;radial=relative-np.outer(axial,axis)
        errors=abs(np.linalg.norm(radial,axis=1)-radius)
        if errors.max()>1e-6 or np.ptp(axial)<1e-6:continue
        directions=radial/np.maximum(np.linalg.norm(radial,axis=1),1e-30)[:,None]
        if np.max(np.linalg.norm(directions-directions[0],axis=1))<.1:continue
        return {'supported':True,'max_radius_error_mm':float(errors.max()),'support_type':face_info(face)['type'],
                'method':'Trimmed CAD support sites measured against declared cylinder axis and radius'}
    return {'supported':False,'method':'No CAD support established the declared cylinder geometry'}


def exercise_step(step_path,output,reference_path=None,*,input_reader=None):
    from mesh2cad.brep import write_step
    from .validation import digest
    output=Path(output);output.mkdir(parents=True,exist_ok=True);step_path=Path(step_path)
    reader=input_reader or read_step
    before=digest(step_path);reference=reader(reference_path) if reference_path else None
    source=reader(step_path);original_checks=step_audit(step_path,shape=source)
    if not original_checks['brep_valid'] or not original_checks['exact_curve_on_surface_valid']:raise ValueError('Independent raw STEP import failed exact editability prerequisites')
    tools,anchor=edit_tools(reference or source);results=[]
    for name,kind,tool,radius in tools:
        start=time.perf_counter();row={'operation':name,'kind':kind,'passed':False}
        try:
            # Each operation starts from an independent shape of the exact input STEP.
            source=reader(step_path);before_volume=_volume(source)
            result=apply_edit(source,tool,kind);path=output/(name+'.step')
            reimported,serialization=checked_edit_export(result,path)
            row['serialization']=serialization
            topology=step_audit(path,shape=reimported);checks=solid_checks(reimported)
            after_volume=_volume(reimported);delta=after_volume-before_volume
            expected=apply_edit(reference,tool,kind) if reference is not None else None
            expected_delta=_volume(expected)-_volume(reference) if expected is not None else None
            bounds=_precise_bounds(reimported)
            row.update(step=str(path),valid=checks['valid'],closed_solid=checks['closed_solid'],solids=checks['solids'],
                       exact_curve_on_surface_valid=topology['exact_curve_on_surface_valid'],free_edges=topology['free_boundary_edges'],
                       invalid_edge_uses=topology['nonmanifold_or_invalid_edge_uses'],before_volume_mm3=before_volume,after_volume_mm3=after_volume,
                       actual_volume_delta_mm3=delta,expected_volume_delta_mm3=expected_delta,
                       independently_imported=True,serialized_roundtrip=True)
            volume_change=abs(delta)>1e-7 and (delta<0 if kind=='cut' else delta>0)
            gate=checks['closed_solid'] and topology['exact_curve_on_surface_valid'] and topology['free_boundary_edges']==0 and topology['nonmanifold_or_invalid_edge_uses']==0 and volume_change
            if radius is not None:
                evidence=cylindrical_radius_evidence(reimported,anchor['point_mm'],anchor['normal'],radius)
                row['specified_radius_mm']=radius;row['specified_cylindrical_radius_present']=evidence['supported']
                row['radius_evidence']=evidence
                gate=gate and row['specified_cylindrical_radius_present']
            if expected is not None:
                expected_checks=solid_checks(expected);bbox_error=float(np.max(abs(bounds-_precise_bounds(expected))))
                delta_error=abs(delta-expected_delta);delta_budget=max(1e-4,abs(expected_delta)*.01)
                row.update(bbox_max_error_vs_paired_CAD_mm=bbox_error,volume_delta_error_mm3=delta_error,volume_delta_error_budget_mm3=delta_budget,
                           topology_solids_match_reference=checks['solids']==expected_checks['solids'],reference_comparison='independent paired CAD edited with same explicit tool')
                gate=gate and bbox_error<=.01 and delta_error<=delta_budget and row['topology_solids_match_reference']
            row['passed']=bool(gate)
        except Exception as exc:row['error']=str(exc)
        row['seconds']=time.perf_counter()-start;results.append(row)
    start=time.perf_counter();row={'operation':'fillet_straight_edge','radius_mm':.3,'passed':False}
    try:
        from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
        from OCP.BRepLib import BRepLib
        selected_reference=reference if reference is not None else reader(step_path)
        expected,points=reference_fillet(selected_reference,.3)
        candidate=reader(step_path);edge=match_straight_edge(candidate,points)
        operation=BRepFilletAPI_MakeFillet(candidate);operation.Add(.3,edge);operation.Build()
        if not operation.IsDone():raise RuntimeError('Candidate fillet operation failed')
        result=operation.Shape();_rebuild_parameters_only_if_invalid(result)
        path=output/'fillet_straight_edge.step';imported,serialization=checked_edit_export(result,path)
        topology=step_audit(path,shape=imported);checks=solid_checks(imported)
        delta=_volume(imported)-_volume(candidate);expected_delta=_volume(expected)-_volume(selected_reference)
        bbox_error=float(np.max(abs(_precise_bounds(imported)-_precise_bounds(expected))))
        delta_error=abs(delta-expected_delta);delta_budget=max(1e-4,abs(expected_delta)*.01)
        radius_present=any(info['type'] in ('cylinder','sphere') and abs(info['params'].get('radius',-1)-.3)<1e-6 for info in map(face_info,faces_of(imported)))
        row.update(step=str(path),reference_selected_edge_endpoints_mm=points.tolist(),selection='reference first; no candidate-success search',
            serialization=serialization,closed_solid=checks['closed_solid'],exact_curve_on_surface_valid=topology['exact_curve_on_surface_valid'],
            free_edges=topology['free_boundary_edges'],invalid_edge_uses=topology['nonmanifold_or_invalid_edge_uses'],
            actual_volume_delta_mm3=delta,expected_volume_delta_mm3=expected_delta,volume_delta_error_mm3=delta_error,
            volume_delta_error_budget_mm3=delta_budget,bbox_max_error_vs_paired_CAD_mm=bbox_error,specified_fillet_radius_present=radius_present)
        row['passed']=bool(checks['closed_solid'] and topology['exact_curve_on_surface_valid'] and topology['free_boundary_edges']==0
            and topology['nonmanifold_or_invalid_edge_uses']==0 and abs(delta)>1e-7 and delta*expected_delta>0 and bbox_error<=.01 and delta_error<=delta_budget and radius_present)
    except Exception as exc:row['error']=str(exc)
    row['seconds']=time.perf_counter()-start;results.append(row)
    if digest(step_path)!=before:raise RuntimeError('Edit probes changed the original exported STEP')
    report={'source_step':str(step_path),'source_step_sha256':before,'original_step_immutable':True,
            'measurement_policy':{'volume':'adaptive OCCT relative epsilon 1e-12','bounds':'AddOptimal on equal exact-rational copies, no triangulation or shape tolerances','targets_unchanged':True},
            'reference':str(reference_path) if reference_path else None,'tools':anchor,'operations':results,
            'scope':'Native Open CASCADE BRep drill, boss, pocket and reference-selected straight-edge fillet; no original sketches/history or arbitrary direct-face edits claimed'}
    (output/'editability.json').write_text(json.dumps(report,indent=2,default=str));return report


def exercise_step_with_input_reuse(step_path,output,reference_path=None):
    """Same gates; independent native input copies and fresh edited STEP imports."""
    from .independent_step_inputs import IndependentStepInputs
    with IndependentStepInputs(output) as reader:
        result=exercise_step(step_path,output,reference_path,input_reader=reader)
        result['input_import_reuse']={**reader.stats,'scope':'One immutable STEP import per input; independent native restoration per edit; every edited STEP freshly imported and checked','tolerances_or_gate_predicates_changed':False}
    (Path(output)/'editability.json').write_text(json.dumps(result,indent=2,default=str))
    return result
