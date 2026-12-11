"""Browser job worker. Runs only in the isolated converter interpreter."""
from __future__ import annotations
import argparse,json,time,sys,contextlib,os
from pathlib import Path
import numpy as np
import trimesh
from .convert import convert_mesh
try:
    from converter_app.atomic_json import write_json_atomic
except ModuleNotFoundError:
    from converter_app.atomic_json import write_json_atomic
from .validation import source_health,digest
from .topology_audit import mesh_incidence


def write(path,value):
    write_json_atomic(path,value,default=lambda v:v.tolist() if hasattr(v,'tolist') else str(v))


def progress(folder,stage,message):
    write(folder/'progress.json',{'stage':stage,'message':message,'updated_at':time.time()})
    print(f'[{time.strftime("%Y-%m-%dT%H:%M:%S")}] STAGE {stage}: {message}',flush=True)


def source_preview(folder,mesh_path=None,display_name='source.display.json',info_name='source-info.json',artifact_role='source'):
    progress(folder,'inspect','Reading the original STL and checking mesh topology')
    mesh_path=Path(mesh_path) if mesh_path is not None else folder/'source.stl'
    mesh=trimesh.load(str(mesh_path),force='mesh',process=False)
    if not len(mesh.faces) or len(mesh.faces)>2000000:raise ValueError('STL must contain 1-2,000,000 triangles')
    if not np.isfinite(mesh.vertices).all():raise ValueError('STL contains non-finite coordinates')
    raw_triangles=len(mesh.faces)
    from .topology_audit import weld
    vertices,faces=weld(mesh.vertices,mesh.faces,0.)
    mesh=trimesh.Trimesh(vertices,faces,process=False)  # Exact indexing only; source bytes remain untouched.
    health=source_health(mesh);incidence=mesh_incidence(mesh.vertices,mesh.faces)
    info={'health':health,'incidence':incidence,'raw_triangles':raw_triangles,'sha256':digest(mesh_path),'units':'mm','representation':'triangle mesh; analytic surfaces are not yet known'}
    write(folder/info_name,info)
    # Display density can be reduced without changing the conversion input.
    ids=np.arange(len(mesh.faces));stride=max(1,int(np.ceil(len(ids)/100000)));ids=ids[::stride]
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
    from .crossing_repair import repair_crossings
    originals=[path for path in folder.glob('original.*') if path.suffix.lower() in FORMATS]
    if not originals:
        return source_preflight(folder,source_preview(folder))  # Source-only jobs.
    if len(originals)!=1:raise ValueError('A project must contain exactly one immutable original upload')
    progress(folder,'inspect','Reading the upload, its units and all mesh instances')
    imported=prepare_import(originals[0],folder/'imported.stl',folder/'import-report.json')
    shells = imported['connected_shells']
    progress(folder, 'inspect', f"Checking {imported['triangles']:,} triangles across {shells:,} connected {'shell' if shells == 1 else 'shells'}")
    repair_path=folder/'repair-report.json'
    repaired_path=folder/'repaired.stl'
    repaired=repair_mesh_file(folder/'imported.stl',repaired_path,repair_path)
    source=folder/'source.stl'
    effective=repaired_path if repaired['usable_mesh'] else folder/'imported.stl'
    source.write_bytes(effective.read_bytes())
    repaired=repair_crossings(source,repaired_path,folder/'source-intersections.json',
                             repaired,lambda stage,message:progress(folder,stage,message))
    if repaired['usable_mesh'] and repaired['repaired_sha256']!=digest(source):
        source.write_bytes(repaired_path.read_bytes())
    write(repair_path,repaired)
    if digest(originals[0])!=imported['original_sha256']:raise RuntimeError('Original upload changed during preparation')
    return source_preflight(folder,_project_previews(folder,imported,repaired))


def candidate_preview(folder,shape=None):
    from .surface_proxy import surface_proxy
    from .occ_tools import read_step,faces_of,face_info,edge_polylines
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
    artifact=folder.name+'-candidate'
    write(folder/'candidate.display.json',{'artifact_id':artifact,'geometry_version_id':artifact,'authoritative_representation':'brep','positions':vertices[:,[0,2,1]].reshape(-1).tolist(),'normals':np.asarray(normals).reshape(-1).tolist(),'indices':triangles[:,[0,2,1]].reshape(-1).tolist(),'triangle_face_ids':[f'F{i+1:04d}' for i in labels],'tessellation_deflection_mm':.025,'tessellation_angular_deflection_rad':.3,'identity_note':'BRep face IDs scoped to this candidate; display tessellation is not the BRep','edge_positions':edge_points,'edge_source':'brep_curves','edge_display_deflection_mm':.01})
    meta={}
    for i,face in enumerate(faces):
        info=face_info(face);props=GProp_GProps();BRepGProp.SurfaceProperties_s(face,props);c=props.CentreOfMass();fid=f'F{i+1:04d}'
        meta[fid]={'id':fid,'surface_type':info['type'],'area_mm2':info['area'],'centroid_mm':[c.X(),c.Y(),c.Z()],'radius_mm':info['params'].get('radius'),'analytic_parameters':info['params'],'adjacent_face_ids':[],'boundary_edge_ids':[]}
    write(folder/'candidate.analysis.json',{'artifact_id':artifact,'geometry_version_id':artifact,'face_count':len(faces),'edge_count':0,'summary':{},'faces':meta,'edges':{},'solids':{}})


@contextlib.contextmanager
def worker_lock(folder):
    path=folder.parent/'converter.lock'
    # Open for read/write without append-only access or truncation. Windows
    # needs write-data access to take an exclusive byte-range lock.
    with os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, 'O_BINARY', 0)), 'r+b') as handle:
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


def main():
    for stream in (sys.stdout,sys.stderr):
        if stream is not None and hasattr(stream,'reconfigure'):stream.reconfigure(line_buffering=True,write_through=True)
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('action',choices=['prepare','convert','preview']);parser.add_argument('folder',type=Path)
    parser.add_argument('--policy',choices=['analytic','mesh','faceted'],default='analytic');parser.add_argument('--tolerance',type=float,default=.01)
    parser.add_argument('--intent-json',help='JSON containing user-confirmed smooth-feature dimensions')
    parser.add_argument('--strategy',choices=['auto','generic','radial_shell','mechanical_joint','smooth_dome','smooth_primitives','general_smooth'],default='auto')
    parser.add_argument('--strategy-options-json',default='{}')
    args=parser.parse_args();folder=args.folder
    from .thread_intent import validate_intent
    intent=validate_intent(json.loads(args.intent_json) if args.intent_json is not None else None,args.policy)
    with worker_lock(folder):
        if args.action=='prepare':
            info=prepare_project(folder)
            ready=info['surface_crossings']['passed'] and info.get('repair',{}).get('status','ready')=='ready'
            progress(folder,'ready','Mesh checks complete. Ready to convert.' if ready else 'Mesh inspection complete. Review the repair results.')
            return 0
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
        profile_source=None
        if original_before is not None:
            import_report=json.loads((folder/'import-report.json').read_text(encoding='utf-8'))
            repair_report=json.loads((folder/'repair-report.json').read_text(encoding='utf-8'))
            imported=folder/'imported.stl'
            # Grid repair changes the radial profiles. Preserve their detail
            # for that fitter while the repaired copy remains the preflight gate.
            if (args.policy=='analytic' and args.strategy=='auto' and intent is None
                    and original_before==import_report['original_sha256']
                    and repair_report['status']=='ready'
                    and any(op['operation']=='reconstruct_crossing_shell' for op in repair_report['operations'])
                    and imported.is_file() and digest(imported)==import_report['normalized_sha256']):
                profile_source=imported
        runtime={}
        quality=convert_mesh(folder/'source.stl',folder/'candidate.step',args.tolerance,args.policy,progress=lambda stage,message:progress(folder,stage,message),runtime=runtime,
            strategy=args.strategy,strategy_options=json.loads(args.strategy_options_json),original_profiles=profile_source,**options)
        if original_before is not None:
            original_immutable=digest(originals[0])==original_before
            if not original_immutable:raise RuntimeError('Original upload changed during conversion')
            quality['input_pipeline']={'original_upload_sha256':original_before,'original_upload_immutable':True,
                                       'imported_sha256':import_report['normalized_sha256'],'effective_source_sha256':digest(folder/'source.stl'),
                                       'deviation_reference':quality.get('fit_reference','cleaned mesh' if repair_report['status']=='ready' and repair_report['changed'] else 'normalized original mesh'),
                                       'repair_status':repair_report['status'],'repair_operations':repair_report['operations']}
        quality['source_intersection_preflight']=source_check
        quality['acceptance']['source_intersection_preflight_passed']=True
        if quality.get('required_acceptance_checks') is not None:quality['required_acceptance_checks'].append('source_intersection_preflight_passed')
        from .cad_export import classify
        quality['download']=classify(quality)
        write(folder/'candidate.evaluation.json',quality)
        if not (folder/'candidate.step').is_file():
            if quality.get('acceptance',{}).get('accepted') is True:raise RuntimeError('Accepted conversion did not produce a STEP artifact')
            reconstruction=quality.get('reconstruction') or {}
            progress(folder,'unsupported',reconstruction.get('message') or 'This mesh does not support the requested reconstruction. See the evaluation report.')
            return 2
        candidate_preview(folder,shape=runtime.get('validated_shape'))
        progress(folder,'complete','Candidate built and measured. Review the quality results.')
        return 0 if quality['acceptance']['accepted'] else 2

if __name__=='__main__':raise SystemExit(main())
