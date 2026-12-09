"""Local mesh workbench routes. Uploads and downloads are job-scoped."""
from pathlib import Path
from typing import Literal
from fastapi import APIRouter,UploadFile,File,HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field,ConfigDict,model_validator
from recovery.thread_intent import SmoothIntent
from recovery.reconstruction import Strategy,StrategyOptions,validate_strategy
from converter_app.config import REPO_ROOT
from converter_app.services.mesh_jobs import MeshJobs,MeshBusyError,MAX_CAD_TRIANGLES
from recovery.faceted import MAX_FACETED_TRIANGLES

router=APIRouter(prefix='/mesh',tags=['mesh recovery']);jobs=MeshJobs()
BOLT_INTENT={'thread_pitch_mm':1.5,'head_diameter_mm':16.0,'overall_length_mm':34.8}
BOLT_SHA256='d852412ab1b73b6409dd1e366e3f68251e475fa70949b4d60cd816c9fc679670'

class ConversionRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    policy:Literal['analytic','mesh','faceted']='analytic'
    tolerance_mm:float=Field(default=.01,gt=0,le=1,allow_inf_nan=False)
    intent:SmoothIntent|None=None
    strategy:Strategy='auto'
    strategy_options:StrategyOptions|None=None

    @model_validator(mode='after')
    def compatible_intent(self):
        validate_strategy(self.strategy,self.strategy_options,self.policy,self.intent)
        if self.intent is not None and self.policy!='analytic':
            raise ValueError('Known dimensions require Smooth analytic')
        return self

@router.get('/status')
def status():return {'available':jobs.available(),'busy':bool(jobs.active),'max_upload_mb':50,'supported_formats':['stl','obj','3mf'],'max_import_triangles':2000000,'cad_triangle_limit':MAX_CAD_TRIANGLES,'faceted_triangle_limit':MAX_FACETED_TRIANGLES,'sample_available':(REPO_ROOT/'fixtures/mesh_recovery/Bolt_Test.stl').is_file()}

@router.get('/project')
def current_project():return jobs.project()

@router.post('/project/new')
def new_project():return jobs.new_project()

def invoke(call):
    try:return call()
    except MeshBusyError as exc:raise HTTPException(409,str(exc)) from exc
    except KeyError as exc:raise HTTPException(404,'Job not found') from exc
    except ValueError as exc:raise HTTPException(400,str(exc)) from exc

@router.post('/jobs',status_code=201)
async def upload(file:UploadFile=File(...)):
    chunks=[];size=0
    while chunk:=await file.read(1024*1024):
        size+=len(chunk)
        if size>50*1024*1024:raise HTTPException(413,'Mesh exceeds the 50 MB limit')
        chunks.append(chunk)
    return invoke(lambda:jobs.create(b''.join(chunks),file.filename or 'source.stl'))

@router.post('/samples/plate',status_code=201)
def sample():
    path=REPO_ROOT/'fixtures/mesh_recovery/drilled-plate.stl'
    if not path.is_file():raise HTTPException(404,'Sample fixture is unavailable')
    return invoke(lambda:jobs.create(path.read_bytes(),'Drilled plate sample.stl'))

@router.post('/samples/bolt',status_code=201)
def bolt_sample():
    import hashlib
    path=REPO_ROOT/'fixtures/mesh_recovery/Bolt_Test.stl'
    if not path.is_file():raise HTTPException(404,'Bolt sample is unavailable')
    data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=BOLT_SHA256:raise HTTPException(500,'Bolt sample integrity check failed')
    return invoke(lambda:jobs.create(data,'Bolt_Test.stl',intent=dict(BOLT_INTENT)))

@router.get('/jobs/{job_id}')
def get_job(job_id:str):return invoke(lambda:jobs.get(job_id))

@router.post('/jobs/{job_id}/convert',status_code=202)
def convert(job_id:str,body:ConversionRequest):
    return invoke(lambda:jobs.convert(job_id,body.policy,body.tolerance_mm,intent=body.intent.model_dump() if body.intent else None,
        strategy=body.strategy,strategy_options=body.strategy_options.model_dump() if body.strategy_options else None))

@router.get('/jobs/{job_id}/display/{role}')
def display(job_id:str,role:Literal['source','working','candidate']):
    folder=invoke(lambda:jobs.folder(job_id));path=folder/f'{role}.display.json'
    if not path.is_file():raise HTTPException(404,'Preview is not ready')
    return FileResponse(path,media_type='application/json')

@router.get('/jobs/{job_id}/analysis')
def analysis(job_id:str):
    path=invoke(lambda:jobs.folder(job_id))/'candidate.analysis.json'
    if not path.is_file():raise HTTPException(404,'Candidate analysis is not ready')
    return FileResponse(path,media_type='application/json')

@router.get('/jobs/{job_id}/download/{artifact}')
def download(job_id:str,artifact:Literal['step','report','construction','source','original','cleaned','repair','import','log','smooth_report','source_check']):
    if artifact=='step':
        job=invoke(lambda:jobs.get(job_id))
        if not step_export_allowed(job):
            raise HTTPException(409,'STEP export requires a completed candidate that passed all required acceptance checks. Reports and logs remain available.')
    job=invoke(lambda:jobs.get(job_id))
    if artifact=='cleaned' and not job.get('cleaned_mesh_ready'):raise HTTPException(409,'No validated cleaned mesh is available; the original is preserved')
    folder=invoke(lambda:jobs.folder(job_id));names={'step':'candidate.step','report':'candidate.evaluation.json','construction':'candidate.construction.json','source':'source.stl','original':job.get('original_filename','source.stl'),'cleaned':'repaired.stl','repair':'repair-report.json','import':'import-report.json','log':'worker.log','smooth_report':'smooth-candidate.evaluation.json','source_check':'source-intersections.json'}
    path=folder/names[artifact]
    if not path.is_file():raise HTTPException(404,'Artifact is not ready')
    return FileResponse(path,filename=names[artifact],media_type='application/octet-stream')


def step_export_allowed(job):
    if job.get('source_intersections',{}).get('passed') is False:return False
    quality=job.get('quality') or {};checks=quality.get('acceptance') or {}
    if job.get('status')!='complete' or checks.get('accepted') is not True:
        return False
    common=['valid_complete_solid','manifold_step_topology','manifold_source_topology',
            'source_topology_preserved','source_immutable','has_recovered_curved_faces']
    criteria=quality.get('criteria_policy','source_fidelity')
    if criteria=='smooth_user_intent':
        try:SmoothIntent.model_validate(job.get('intent'))
        except ValueError:return False
        required=common+['user_dimensions_satisfied','thread_feature_evidence_supported',
                         'native_curve_on_surface_within_bound']
        declared=quality.get('required_acceptance_checks')
        if not isinstance(declared,list) or not declared:return False
        required+=declared
    elif criteria=='source_fidelity':
        required=common+['sampled_fidelity_within_target','exact_curve_on_surface_valid']
    elif criteria=='planar_source_fidelity':
        if quality.get('representation',{}).get('classification')!='planar_mesh_reconstruction':return False
        declared=quality.get('required_acceptance_checks')
        if not isinstance(declared,list) or not declared:return False
        required=[key for key in common if key!='has_recovered_curved_faces']+['sampled_fidelity_within_target','exact_curve_on_surface_valid','planar_reconstruction_supported']+declared
    elif criteria=='faceted_source_fidelity':
        if quality.get('representation',{}).get('classification')!='faithful_faceted_solid':return False
        declared=quality.get('required_acceptance_checks')
        if not isinstance(declared,list) or not declared:return False
        required=[key for key in common if key!='has_recovered_curved_faces']+['sampled_fidelity_within_target','exact_curve_on_surface_valid']+declared
    elif criteria=='smooth_reconstruction':
        reconstruction=quality.get('reconstruction') or {}
        if reconstruction.get('strategy') not in ('radial_shell','mechanical_joint','smooth_dome') or reconstruction.get('status')!='ready':return False
        declared=quality.get('required_acceptance_checks')
        if not isinstance(declared,list) or not declared:return False
        if reconstruction.get('strategy')=='smooth_dome':
            required=common+['sampled_fidelity_within_target','exact_curve_on_surface_valid','compact_smooth_dome','required_height_satisfied']+declared
        else:
            required=common+['sampled_fidelity_within_target','volume_change_within_reference_limit',
                             'reference_boundary_distance_within_target']+declared
    else:return False
    return all(isinstance(key,str) and checks.get(key) is True for key in required)
