"""Strict coplanar face consolidation; no curved fitting or source smoothing."""
import numpy as np
from .occ_tools import faces_of,face_info,solid_checks,bbox_diag


def consolidate_planar(shape):
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GProp import GProp_GProps
    from OCP.BRepGProp import BRepGProp
    faces=faces_of(shape)
    report={'used':False,'input_faces':len(faces),'output_faces':len(faces),'linear_precision_mm':1e-7,'angular_precision_radians':1e-12,
            'operation':'OCCT same-domain planar face/collinear edge union on private copy; no surface fitting',
            'source_geometry_preserved':False}
    if not all(face_info(face)['type']=='plane' for face in faces):report['reason']='Nonplanar input is outside this bounded operation';return shape,report
    before=solid_checks(shape);before_bounds=bbox_diag(shape)[1]
    def area(value):
        props=GProp_GProps();BRepGProp.SurfaceProperties_s(value,props);return float(props.Mass())
    before_area=area(shape)
    try:
        operation=ShapeUpgrade_UnifySameDomain(BRepBuilderAPI_Copy(shape,True,False).Shape(),True,True,False)
        operation.SetLinearTolerance(1e-7);operation.SetAngularTolerance(1e-12);operation.Build();candidate=operation.Shape()
        outfaces=faces_of(candidate);report['proposed_faces']=len(outfaces)
        if len(outfaces)>=len(faces):report['reason']='No strict coplanar reduction';return shape,report
        after=solid_checks(candidate);bound_delta=float(np.max(abs(bbox_diag(candidate)[1]-before_bounds)))
        volume_delta=abs(after['volume']-before['volume']);area_delta=abs(area(candidate)-before_area)
        exact=bool(BRepCheck_Analyzer(candidate,True,True,True).IsValid())
        # Every resulting support must still be an original plane. This check
        # uses cross-product angular error, not a loose cosine comparison.
        originals=[]
        for face in faces:
            plane=BRepAdaptor_Surface(face).Plane();point=plane.Location();normal=plane.Axis().Direction()
            originals.append((np.array([point.X(),point.Y(),point.Z()]),np.array([normal.X(),normal.Y(),normal.Z()])))
        from scipy.spatial import cKDTree
        def key(point,normal):
            normal=normal.copy()
            if normal[int(np.argmax(abs(normal)))]<0:normal=-normal
            return np.r_[normal*1e12,float(point@normal)*1e7]
        plane_index=cKDTree(np.asarray([key(p,n) for p,n in originals]))
        unchanged=True
        for face in outfaces:
            if face_info(face)['type']!='plane':unchanged=False;break
            plane=BRepAdaptor_Surface(face).Plane();point=plane.Location();normal=plane.Axis().Direction()
            p=np.array([point.X(),point.Y(),point.Z()]);n=np.array([normal.X(),normal.Y(),normal.Z()])
            nearby=plane_index.query_ball_point(key(p,n),r=2.)
            if not any(np.linalg.norm(np.cross(n,originals[i][1]))<=1e-12 and abs(float((p-originals[i][0])@originals[i][1]))<=1e-7 for i in nearby):unchanged=False;break
        report.update(native_exact_valid=exact,bbox_change_mm=bound_delta,volume_change_mm3=volume_delta,surface_area_change_mm2=area_delta,original_planar_supports_retained=unchanged)
        if not (after['closed_solid'] and after['solids']==before['solids'] and exact and unchanged
                and bound_delta<=1e-7 and volume_delta<=max(1e-7,abs(before['volume'])*1e-10)
                and area_delta<=max(1e-7,before_area*1e-10)):
            report['reason']='Consolidation failed immutable-geometry checks';return shape,report
        report.update(used=True,output_faces=len(outfaces),source_geometry_preserved=True)
        return candidate,report
    except Exception as exc:report['reason']=str(exc);return shape,report
