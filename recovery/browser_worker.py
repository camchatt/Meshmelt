"""Browser job worker. Runs only in the isolated converter interpreter."""
from __future__ import annotations
import argparse,json,time,sys,contextlib,os
from pathlib import Path
import numpy as np
import trimesh
from .convert import convert_mesh
from .automatic_fallback import install_desktop_default
convert_mesh=install_desktop_default(convert_mesh)
try:
    from converter_app.atomic_json import write_json_atomic
except ModuleNotFoundError:
    from converter_app.atomic_json import write_json_atomic
from .validation import source_health,digest
from .topology_audit import mesh_incidence


def write(path,value):
    write_json_atomic(path,value,default=lambda v:v.tolist() if hasattr(v,'tolist') else str(v))


def progress(folder,stage,message):
    from converter_app.runtime_diagnostics import stage_metrics
    metrics=stage_metrics()
    write(folder/'progress.json',{'stage':stage,'message':message,'updated_at':time.time(),**metrics})
    print(f'[{time.strftime("%Y-%m-%dT%H:%M:%S")}] STAGE {stage}: {message} [worker wall={metrics["worker_elapsed_seconds"]:.3f}s cpu={metrics["worker_cpu_seconds"]:.3f}s pid={metrics["worker_pid"]}]',flush=True)


def source_preview(folder,mesh_path=None,display_name='source.display.json',info_name='source-info.json',artifact_role='source'):
    progress(folder,'inspect','Reading the original STL and checking mesh topology')
    mesh_path=Path(mesh_path) if mesh_path is not None else folder/'source.stl'
    mesh=trimesh.load(str(mesh_path),force='mesh',process=False)
    if not len(mesh.faces) or len(mesh.faces)>2000000:raise ValueError('STL must contain 1–2,000,000 triangles')
    if not np.isfinite(mesh.vertices).all():raise ValueError('STL contains non-finite coordinates')
    raw_triangles=len(mesh.faces)
    from .topology_audit import weld
    vertices,faces=weld(mesh.vertices,mesh.faces,0.)
    mesh=trimesh.Trimesh(vertices,faces,process=False)  # Exact indexing only; source bytes remain untouched.
    health=source_health(mesh);incidence=mesh_incidence(mesh.vertices,mesh.faces)
    info={'health':health,'incidence':incidence,'raw_triangles':raw_triangles,'sha256':digest(mesh_path),'units':'mm','representation':'triangle mesh; analytic surfaces are not yet known'}
    write(folder/info_name,info)
    # Preserve every face: stride sampling leaves holes in the displayed surface.
    ids=np.arange(len(mesh.faces));stride=1
    t=np.asarray(mesh.triangles)[ids];positions=t[:,:,[0,2,1]].reshape(-1,3)
    n=np.asarray(mesh.face_normals)[ids][:,[0,2,1]];normals=np.repeat(n,3,axis=0)
    indices=np.arange(len(positions)).reshape(-1,3)[:,[0,2,1]]
    face_ids=[f'T{i+1:06d}' for i in ids]
    write(folder/display_name,{'artifact_id':folder.name+'-'+artifact_role,'geometry_version_id':folder.name+'-'+artifact_role,'authoritative_representation':'mesh','positions':positions.reshape(-1).tolist(),'normals':normals.reshape(-1).tolist(),'indices':indices.reshape(-1).tolist(),'triangle_face_ids':face_ids,'identity_note':'Source triangle IDs; not CAD faces','preview_stride':stride})
    return info


def _project_previews(folder,import_report,repair_report):
    original=source_preview(folder,folder/'imported.stl',info_name='original-info.json')
    changed=digest(folder/'source.stl')!=digest(folder/'imported.stl')
    if changed:
        effective=source_preview(folder,folder/'source.stl',display_name='working.display.json',artifact_role='working')
    else:effective=dict(original)
    effective.update(original_health=original['health'],original_incidence=original['incidence'],
                     original_upload_sha256=import_report['original_sha256'],imported_sha256=import_report['normalized_sha256'],
                     working_sha256=digest(folder/'source.stl'),working_geometry_changed=changed,
                     repair={key:repair_report[key] for key in ('status','changed','message')},
                     import_format=import_report['format'],unit_authority=import_report['unit_authority'])
    write(folder/'source-info.json',effective)
    return effective


def source_preflight(folder,info):
    from .mesh_intersections import check_source_file
    report=check_source_file(folder/'source.stl',folder/'source-intersections.json',lambda stage,message:progress(folder,stage,message))
    info['surface_crossings']={key:report[key] for key in ('status','passed','message','source_sha256')}
    write(folder/'source-info.json',info);return info


def prepare_project(folder):
    from .mesh_import import FORMATS,prepare_import
    from .mesh_repair import repair_mesh_file
    originals=[path for path in folder.glob('original.*') if path.suffix.lower() in FORMATS]
    if not originals:
        return source_preflight(folder,source_preview(folder))  # Source-only jobs.
    if len(originals)!=1:raise ValueError('A project must contain exactly one immutable original upload')
    progress(folder,'inspect','Reading the upload, its units and all mesh instances')
    imported=prepare_import(originals[0],folder/'imported.stl',folder/'import-report.json')
    progress(folder,'inspect','Checking mesh topology and preparing an auditable cleanup candidate')
    repaired=repair_mesh_file(folder/'imported.stl',folder/'repaired.stl',folder/'repair-report.json')
    effective=folder/('repaired.stl' if repaired['status']=='ready' else 'imported.stl')
    (folder/'source.stl').write_bytes(effective.read_bytes())
    from .mesh_crossing_repair import repair_crossings
    (folder/'crossing-input.stl').write_bytes(effective.read_bytes())
    crossing=repair_crossings(folder/'crossing-input.stl',folder/'crossing-repaired.stl',folder/'crossing-repair-report.json',
                              lambda stage,message:progress(folder,stage,message))
    repaired['crossing_repair']={key:crossing[key] for key in ('status','changed','message','backend','repaired_sha256','validation','engine') if key in crossing}
    if crossing['status']=='ready' and crossing['changed']:
        (folder/'source.stl').write_bytes((folder/'crossing-repaired.stl').read_bytes())
        (folder/'repaired.stl').write_bytes((folder/'crossing-repaired.stl').read_bytes())
        repaired.update(status='ready',usable_mesh=True,changed=True,message=crossing['message'],
                        repaired_sha256=crossing['repaired_sha256'],after=crossing['validation']['health'])
        repaired['operations'].append({'operation':'repair_surface_crossings','description':crossing['message'],'backend':crossing['backend']})
    elif crossing['status']=='unresolved':
        repaired.update(status='needs_review',usable_mesh=False,message=crossing['message'])
    write(folder/'repair-report.json',repaired)
    from .mesh_intersections import cache_source_audit
    if crossing['status']=='ready':
        validation=crossing['validation']
        cache_source_audit(folder/'source.stl',folder/'source-intersections.json',validation['crossing_audit'],validation['adjacent_crossing_audit'])
    elif 'source_crossing_audit' in crossing:
        cache_source_audit(folder/'source.stl',folder/'source-intersections.json',crossing['source_crossing_audit'],crossing.get('source_adjacent_crossing_audit'))
    if digest(originals[0])!=imported['original_sha256']:raise RuntimeError('Original upload changed during preparation')
    if digest(originals[0])!=imported['original_sha256']:raise RuntimeError('Original upload changed during preparation')
    return source_preflight(folder,_project_previews(folder,imported,repaired))


def candidate_preview(folder,shape=None):
    from .surface_proxy import surface_proxy
    from .occ_tools import read_step,faces_of,face_info,edge_polylines,surface_isocurves
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.gp import gp_Pnt,gp_Vec
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    progress(folder,'preview','Preparing the interactive BRep preview')
    if shape is None:shape=read_step(folder/'candidate.step')
    faces=faces_of(shape)
    vertices,triangles,labels,uv,vertex_faces,adaptors,missing=surface_proxy(shape,.025,angular_deflection=.3)
    normals=[]
    for (u,v),fi in zip(uv,vertex_faces):
        p=gp_Pnt();du=gp_Vec();dv=gp_Vec();adaptors[fi].D1(float(u),float(v),p,du,dv)
        n=np.cross([du.X(),du.Y(),du.Z()],[dv.X(),dv.Y(),dv.Z()]);length=np.linalg.norm(n)
        n=n/length if length>1e-12 else np.array([0.,0.,1.])
        if faces[fi].Orientation()==TopAbs_REVERSED:n=-n
        normals.append(n[[0,2,1]])
    # Sample exact topological edge curves, never surface-triangulation edges.
    edge_points=edge_polylines(shape,.01,.05).reshape(-1,3)[:,[0,2,1]].reshape(-1).tolist()
    try:
        iso_segments,iso_report=surface_isocurves(shape)
        iso_points=iso_segments.reshape(-1,3)[:,[0,2,1]].reshape(-1).tolist()
    except Exception:
        iso_points=[];iso_report={'status':'unavailable','faces_total':len(faces),'faces_drawn':0,'faces_skipped':len(faces),'curve_count':0,'segment_count':0,'limitations':['Optional surface isocurve preview was unavailable.'],'display_only':True}
    artifact=folder.name+'-candidate'
    write(folder/'candidate.display.json',{'artifact_id':artifact,'geometry_version_id':artifact,'authoritative_representation':'brep','positions':vertices[:,[0,2,1]].reshape(-1).tolist(),'normals':np.asarray(normals).reshape(-1).tolist(),'indices':triangles[:,[0,2,1]].reshape(-1).tolist(),'triangle_face_ids':[f'F{i+1:04d}' for i in labels],'tessellation_deflection_mm':.025,'tessellation_angular_deflection_rad':.3,'identity_note':'BRep face IDs scoped to this candidate; display tessellation is not the BRep','edge_positions':edge_points,'edge_source':'brep_curves','edge_display_deflection_mm':.01,'iso_positions':iso_points,'iso_source':'brep_surface_isocurves','iso_report':iso_report})
    meta={}
    for i,face in enumerate(faces):
        info=face_info(face);props=GProp_GProps();BRepGProp.SurfaceProperties_s(face,props);c=props.CentreOfMass();fid=f'F{i+1:04d}'
        meta[fid]={'id':fid,'surface_type':info['type'],'area_mm2':info['area'],'centroid_mm':[c.X(),c.Y(),c.Z()],'radius_mm':info['params'].get('radius'),'analytic_parameters':info['params'],'adjacent_face_ids':[],'boundary_edge_ids':[]}
    write(folder/'candidate.analysis.json',{'artifact_id':artifact,'geometry_version_id':artifact,'face_count':len(faces),'edge_count':0,'summary':{},'faces':meta,'edges':{},'solids':{}})


@contextlib.contextmanager
def worker_lock(folder):
    path=folder.parent/'converter.lock'
    with path.open('a+b') as handle:
        if handle.tell()==0:handle.write(b'0');handle.flush()
        handle.seek(0)
        if os.name=='nt':
            import msvcrt
            try:msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            except OSError as exc:raise RuntimeError('Another local geometry worker is still running') from exc
            try:yield
            finally:handle.seek(0);msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
        else:
            import fcntl
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            try:yield
            finally:fcntl.flock(handle,fcntl.LOCK_UN)


def _main():
    for stream in (sys.stdout,sys.stderr):
        if stream is not None and hasattr(stream,'reconfigure'):stream.reconfigure(line_buffering=True,write_through=True)
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('action',choices=['prepare','convert','preview']);parser.add_argument('folder',type=Path)
    parser.add_argument('--policy',choices=['analytic','mesh','faceted'],default='analytic');parser.add_argument('--tolerance',type=float,default=.01)
    parser.add_argument('--intent-json',help='JSON containing user-confirmed smooth-feature dimensions')
    parser.add_argument('--strategy',choices=['auto','generic','radial_shell','mechanical_joint','smooth_dome','smooth_primitives','general_smooth'],default='auto')
    parser.add_argument('--strategy-options-json',default='{}')
    args=parser.parse_args();folder=args.folder
    from converter_app.runtime_diagnostics import runtime_record
    write(folder/'worker-runtime.json',runtime_record(args.action))
    from .thread_intent import validate_intent
    intent=validate_intent(json.loads(args.intent_json) if args.intent_json is not None else None,args.policy)
    with worker_lock(folder):
        if args.action=='prepare':prepare_project(folder);progress(folder,'ready','Mesh inspected. Review the cleanup result or convert to CAD.');return 0
        if args.action=='preview':
            if (folder/'import-report.json').is_file() and (folder/'repair-report.json').is_file():
                _project_previews(folder,json.loads((folder/'import-report.json').read_text(encoding='utf-8')),json.loads((folder/'repair-report.json').read_text(encoding='utf-8')))
            else:source_preview(folder)
            candidate_preview(folder);progress(folder,'complete','Preview refreshed with topological BRep edge curves.');return 0
        options={'intent':intent} if intent is not None else {}
        originals=[p for p in folder.glob('original.*') if p.suffix.lower() in ('.stl','.obj','.3mf')]
        original_before=digest(originals[0]) if len(originals)==1 else None
        from .mesh_intersections import check_source_file
        source_check=check_source_file(folder/'source.stl',folder/'source-intersections.json',lambda stage,message:progress(folder,stage,message))
        if not source_check['passed']:raise ValueError(source_check['message'])
        runtime={}
        profile_source = None
        if original_before is not None:
            import_report = json.loads((folder/'import-report.json').read_text(encoding='utf-8'))
            repair_report = json.loads((folder/'repair-report.json').read_text(encoding='utf-8'))
            imported = folder/'imported.stl'
            if (args.policy == 'analytic' and args.strategy == 'auto' and intent is None
                    and original_before == import_report['original_sha256']
                    and repair_report['status'] == 'ready' and repair_report.get('crossing_repair', {}).get('changed')
                    and repair_report.get('repaired_sha256') == source_check['source_sha256']
                    and imported.is_file() and digest(imported) == import_report['normalized_sha256']):
                profile_source = imported
        quality=convert_mesh(folder/'source.stl',folder/'candidate.step',args.tolerance,args.policy,progress=lambda stage,message:progress(folder,stage,message),runtime=runtime,
            strategy=args.strategy,strategy_options=json.loads(args.strategy_options_json),original_profiles=profile_source,**options)
        if original_before is not None:
            original_immutable=digest(originals[0])==original_before
            if not original_immutable:raise RuntimeError('Original upload changed during conversion')
            quality['input_pipeline']={'original_upload_sha256':original_before,'original_upload_immutable':True,
                                       'imported_sha256':import_report['normalized_sha256'],'effective_source_sha256':digest(folder/'source.stl'),
                                       'deviation_reference':'cleaned mesh' if repair_report['status']=='ready' and repair_report['changed'] else 'normalized original mesh',
                                       'repair_status':repair_report['status'],'repair_operations':repair_report['operations']}
            if repair_report.get('crossing_repair', {}).get('changed') and (folder/'candidate.step').is_file():
                from .validation import validate
                fit = quality['fidelity']
                shape = runtime.get('validated_shape')
                target = quality['target_tolerance_mm']
                profiles_used = quality.get('fit_reference') == 'normalized original mesh'
                other_reference = folder/('source.stl' if profiles_used else 'imported.stl')
                progress(folder, 'validate_upload', 'Checking the finished STEP against both the upload and cleaned mesh')
                other = validate(
                    other_reference, folder/'candidate.step', target,
                    samples=fit['random_samples_per_direction'], proxy_deflection=fit['step_proxy_deflection_mm'],
                    proxy_angle=fit.get('step_proxy_angular_deflection_rad', .06),
                    shape_reader=(lambda _path: shape) if shape is not None else None,
                    reverse_budget=max(50000, fit['random_samples_per_direction'] + 2000),
                )
                acceptance = quality['acceptance']
                if profiles_used:
                    quality['original_upload_fidelity'] = fit
                    passed = acceptance['sampled_fidelity_within_target']
                    quality['fidelity'] = other['fidelity']
                    quality['source'] = str(other_reference)
                    quality['source_sha256'] = digest(other_reference)
                    quality['source_health'] = other['source_health']
                    quality['original_upload_volume_relative_error'] = quality['step_quality']['volume_relative_error']
                    quality['step_quality'] = other['step_quality']
                    acceptance['sampled_fidelity_within_target'] = other['acceptance']['sampled_fidelity_within_target']
                    acceptance['accepted'] = acceptance['accepted'] and acceptance['sampled_fidelity_within_target']
                else:
                    quality['original_upload_fidelity'] = other['fidelity']
                    passed = other['acceptance']['sampled_fidelity_within_target']
                acceptance['original_upload_fit_within_target'] = passed
                required = quality.setdefault('required_acceptance_checks', [k for k in acceptance if k != 'accepted'])
                if 'original_upload_fit_within_target' not in required:
                    required.append('original_upload_fit_within_target')
                acceptance['accepted'] = acceptance['accepted'] and passed
                if not passed and quality.get('reconstruction', {}).get('status') == 'ready':
                    quality['reconstruction']['status'] = 'above_tolerance'
        quality['source_intersection_preflight']=source_check
        quality['acceptance']['source_intersection_preflight_passed']=True
        if quality.get('required_acceptance_checks') is not None:quality['required_acceptance_checks'].append('source_intersection_preflight_passed')
        from .cad_export import classify
        quality['download']=classify(quality,args.policy)

        print(json.dumps({'validation_policy':args.policy,'exact_curve_on_surface_valid':quality.get('acceptance',{}).get('exact_curve_on_surface_valid'),'exact_check_blocking':args.policy=='mesh','download':quality['download']}),flush=True)
        write(folder/'candidate.evaluation.json',quality)
        if not (folder/'candidate.step').is_file():
            if quality.get('acceptance',{}).get('accepted') is True:raise RuntimeError('Accepted conversion did not produce a STEP artifact')
            reconstruction=quality.get('reconstruction') or {}
            progress(folder,'unsupported',reconstruction.get('message') or 'This mesh does not support the requested reconstruction. See the evaluation report.')
            return 2
        if quality['download']['allowed']:
            write(folder/'export-ready.json', {'validated':True,'policy':args.policy,'step_sha256':digest(folder/'candidate.step')})
            progress(folder,'preview','STEP is ready to download. Preparing the CAD preview…')
        try:
            candidate_preview(folder,shape=runtime.get('validated_shape'))
        except Exception as exc:
            import traceback
            traceback.print_exc()
            write(folder/'preview-error.json', {'error':str(exc), 'type':type(exc).__name__})
            print('PREVIEW_WARNING: CAD preview failed; completed CAD validation and STEP artifact are preserved.',flush=True)
        progress(folder,'complete','Candidate built and measured. Review the quality results.')
        return 0 if quality['acceptance']['accepted'] else 2

def main():
    try:
        return _main()
    except Exception as exc:
        import traceback
        traceback.print_exc()
        # argv is also used by the frozen worker entry point.
        folder = Path(sys.argv[2]) if len(sys.argv) > 2 else None
        if folder is not None and folder.is_dir():
            try:
                stage = json.loads((folder/'progress.json').read_text(encoding='utf8')).get('message', 'starting the worker')
            except (OSError, ValueError):
                stage = 'starting the worker'
            detail = str(exc).splitlines()[0][:600] or type(exc).__name__
            if any(word in detail.lower() for word in ('requires', 'unsupported', 'not supported', 'does not match', 'does not contain')):
                action = 'Choose Auto or another recovery method supported by this shape, then convert again.'
            elif isinstance(exc, (ValueError, FileNotFoundError)):
                action = 'Check the mesh format, repair report and dimensions, then reopen or convert a repaired copy.'
            else:
                action = 'Try another recovery mode or reopen the mesh. Download the conversion log for technical details.'
            if not detail.endswith(('.', '!', '?')):detail += '.'
            write(folder/'failure.json', {'type': type(exc).__name__, 'stage': stage,
                'message': f'Processing failed while {stage}: {detail} No STEP is approved. The source is preserved. {action}'})
        return 1
if __name__=='__main__':raise SystemExit(main())
