"""Adaptive curve/pcurve audit and explicitly logged STEP import normalization."""
from .occ_tools import faces_of,edges_of


def read_normalized_step(path,bound_mm=1e-6,*,require_exact=True):
    """Repair only failing imported pcurves; preserve STEP bytes and 3D geometry.

    OCCT's STEP reader can replace stored high-degree pcurves with a coarse
    cubic approximation. Regenerate those parameter curves from the actual 3D
    curves/supports and annotate only their measured numerical consistency.
    The raw import result remains a separate diagnostic.
    """
    import hashlib,math
    from pathlib import Path
    from OCP.BRep import BRep_Tool,BRep_Builder
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepCheck import BRepCheck_Analyzer,BRepCheck_NoError
    from OCP.GeomProjLib import GeomProjLib
    from .occ_tools import read_step
    if not math.isfinite(bound_mm) or not 0<bound_mm<=1e-6:raise ValueError('CAD import consistency bound must be in (0, 1e-6] mm')
    before=hashlib.sha256(Path(path).read_bytes()).hexdigest();shape=read_step(path)
    if not BRepCheck_Analyzer(shape).IsValid():raise RuntimeError('STEP import is not ordinarily valid; pcurve normalization cannot conceal it')
    if not require_exact:
        exact=bool(BRepCheck_Analyzer(shape,True,True,True).IsValid())
        return shape,{'raw_import_exact_curve_on_surface_valid':exact,'normalized_exact_curve_on_surface_valid':exact,
                      'normalization_performed':False,'strict_exact_required':False,'source_step_immutable':True,
                      'diagnostic':'Ordinary kernel validity passed. The strict curve-on-surface result is diagnostic in Smooth mode.'}
    faces=faces_of(shape);edges=edges_of(shape);face_edges=[edges_of(face) for face in faces]
    surfaces=[BRep_Tool.Surface_s(face) for face in faces]
    def curves():
        return [next((item.Curve3D() for item in edge.TShape().Curves() if item.IsCurve3D()),None) for edge in edges]
    originals=curves();check=BRepCheck_Analyzer(shape,True,True,True);raw_valid=bool(check.IsValid())
    raw_audit=curve_consistency(shape,bound_mm=bound_mm);targets=[]
    if not raw_valid:
        for fi,face in enumerate(faces):
            for ei,edge in enumerate(face_edges[fi]):
                statuses=list(check.Result(edge).StatusOnShape(face))
                if any(status!=BRepCheck_NoError for status in statuses):targets.append((fi,ei,edge,face))
        if not targets:raise RuntimeError('Exact STEP failure is not a repairable pcurve-context discrepancy')
    builder=BRep_Builder();records=[]
    for fi,ei,edge,face in targets:
        if BRep_Tool.IsClosed_s(edge,face):raise RuntimeError('Failing periodic seam is outside bounded pcurve normalization')
        curve=BRepAdaptor_Curve(edge);first,last=curve.FirstParameter(),curve.LastParameter()
        pcurve=GeomProjLib.Curve2d_s(BRep_Tool.Curve_s(edge,0.,0.),first,last,BRep_Tool.Surface_s(face),1e-9)
        if pcurve is None:raise RuntimeError('Exact 3D-curve projection onto its support failed')
        builder.UpdateEdge(edge,pcurve,face,BRep_Tool.Tolerance_s(edge));builder.Range(edge,face,first,last)
        records.append({'face':fi,'edge_use':ei,'projection_precision_mm':1e-9})
    audit=curve_consistency(shape,bound_mm=bound_mm)
    if not audit['within_numerical_bound']:raise RuntimeError('Projected STEP pcurves exceed the numerical consistency bound')
    annotations=[]
    for _,_,target,_ in targets:
        if any(target.IsSame(previous) for previous in annotations):continue
        maximum=max(row['max_distance_mm'] for row in audit['edge_uses'] if face_edges[row['face']][row['edge_use']].IsSame(target))
        previous=float(BRep_Tool.Tolerance_s(target));required=max(previous,maximum*1.01+1e-9)
        if required>bound_mm:raise RuntimeError('Measured STEP edge annotation exceeds the numerical consistency bound')
        builder.UpdateEdge(target,required);annotations.append(target)
    same_surfaces=all(old==BRep_Tool.Surface_s(face) for old,face in zip(surfaces,faces))
    same_curves=all(old==new for old,new in zip(originals,curves()))
    exact=bool(BRepCheck_Analyzer(shape,True,True,True).IsValid())
    immutable=hashlib.sha256(Path(path).read_bytes()).hexdigest()==before
    if not exact or not same_surfaces or not same_curves or not immutable:
        raise RuntimeError('STEP pcurve normalization failed exact validity or immutable-geometry checks')
    report={'operation':'Scoped smooth-intent STEP import: regenerate only failing pcurves from unchanged 3D curves and supports',
        'raw_import_exact_curve_on_surface_valid':raw_valid,'normalized_exact_curve_on_surface_valid':exact,
        'raw_import_max_curve_pcurve_distance_mm':raw_audit['max_distance_mm'],
        'normalized_max_curve_pcurve_distance_mm':audit['max_distance_mm'],'numerical_bound_mm':bound_mm,
        'numerical_bound_authority':'Internal CAD representation consistency, not manufacturing or source-mesh fidelity.',
        'projected_edge_uses':records,'tolerance_annotation_edges':len(annotations),
        'max_annotated_edge_tolerance_mm':max((BRep_Tool.Tolerance_s(e) for e in annotations),default=0.),
        'same_surface_handles':same_surfaces,'same_3d_curve_handles':same_curves,'source_step_sha256':before,'source_step_immutable':immutable,
        'diagnostic':'The raw OCCT importer rewrote stored pcurve parameterization; bounded import normalization restores correspondence without changing surfaces or 3D curves.' if not raw_valid else 'Raw STEP import already passes exact checking.'}
    return shape,report


def prepare_step_representation(shape,working_directory):
    """Canonicalize native CAD, retain portable rational surfaces, export good pcurves."""
    import hashlib,tempfile
    from pathlib import Path
    from OCP.BRepLib import BRepLib
    from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert
    from mesh2cad.brep import write_step
    from .occ_tools import read_step,solid_checks
    before=solid_checks(shape)
    with tempfile.TemporaryDirectory(prefix='.native-canonical-',dir=working_directory) as folder:
        path=Path(folder)/'native.step'
        if not write_step(shape,str(path)):raise RuntimeError('Native STEP canonicalization writer failed')
        intermediate_hash=hashlib.sha256(path.read_bytes()).hexdigest();canonical=read_step(path)
        BRepLib.SameParameter_s(canonical,1e-6,True);native_audit=curve_consistency(canonical)
        if not native_audit['within_numerical_bound']:raise RuntimeError('Native edge/pcurve audit exceeds numerical consistency bound')
        rational=BRepBuilderAPI_NurbsConvert(canonical,True).Shape();path=Path(folder)/'rational.step'
        if not write_step(rational,str(path)):raise RuntimeError('Rational STEP preparation writer failed')
        result,normalization=read_normalized_step(path)
    after=solid_checks(result)
    if not after['closed_solid'] or after['solids']!=1:raise RuntimeError('STEP preparation did not retain one closed solid')
    return result,{'native_curve_consistency':native_audit,
        'native_canonicalization':{'operation':'Private native AP214 STEP roundtrip plus OCCT SameParameter; source unchanged',
            'intermediate_sha256':intermediate_hash,'temporary_intermediate_retained':False,'before':before,'after':after},
        'export_pcurve_projection':normalization,
        'export_conversion':{'operation':'OCCT BRepBuilderAPI_NurbsConvert plus audited pcurve projection',
            'classification':'Portable rational surfaces with corrected parameter curves; source geometry unchanged. Raw OCCT import diagnostics are recorded separately.'}}


def curve_consistency(shape,bound_mm=1e-6,annotate=False):
    from OCP.BRepAdaptor import BRepAdaptor_Curve,BRepAdaptor_Curve2d,BRepAdaptor_Surface
    from OCP.Adaptor3d import Adaptor3d_CurveOnSurface
    from OCP.GeomLib import GeomLib_CheckCurveOnSurface
    from OCP.BRep import BRep_Tool,BRep_Builder
    rows=[];skipped=0;builder=BRep_Builder()
    for fi,face in enumerate(faces_of(shape)):
        for ei,edge in enumerate(edges_of(face)):
            if BRep_Tool.Degenerated_s(edge):skipped+=1;continue
            check=GeomLib_CheckCurveOnSurface(BRepAdaptor_Curve(edge))
            check.Perform(Adaptor3d_CurveOnSurface(BRepAdaptor_Curve2d(edge,face),BRepAdaptor_Surface(face)))
            maximum=float(check.MaxDistance()) if check.IsDone() else None
            row={'face':fi,'edge_use':ei,'completed':bool(check.IsDone()),'error_status':check.ErrorStatus(),
                 'max_distance_mm':maximum,'edge_tolerance_mm':float(BRep_Tool.Tolerance_s(edge))}
            rows.append(row)
            if annotate and maximum is not None and maximum<=bound_mm:
                builder.UpdateEdge(edge,max(row['edge_tolerance_mm'],maximum*1.01+1e-9))
    completed=bool(rows) and all(row['completed'] and row['error_status']==0 for row in rows)
    maximum=max((row['max_distance_mm'] for row in rows if row['max_distance_mm'] is not None),default=None)
    return {'method':'OCCT GeomLib_CheckCurveOnSurface adaptive extrema for every nondegenerate face-edge use',
            'numerical_bound_mm':bound_mm,'numerical_bound_authority':'Internal serialization consistency bound, not manufacturing or mesh deviation tolerance.',
            'edge_uses_checked':len(rows),'degenerate_uses_skipped':skipped,'all_checks_completed':completed,
            'max_distance_mm':maximum,'within_numerical_bound':bool(completed and maximum<=bound_mm),
            'geometry_modified':False,'tolerance_annotations_updated':annotate,'edge_uses':rows}
