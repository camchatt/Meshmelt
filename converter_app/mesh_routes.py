"""Local mesh workbench routes. Uploads and downloads are job-scoped."""
from pathlib import Path
import re,json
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

@router.post('/jobs/{job_id}/cancel')
def cancel_job(job_id:str):
    return invoke(lambda:jobs.cancel(job_id))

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

def step_download_filename(source_name):
    """Name exported STEP after the source, without accepting directory/header text."""
    basename=Path(str(source_name or '').replace('\\','/')).name
    stem=Path(basename).stem.strip().rstrip('.')
    stem=re.sub(r'[\x00-\x1f\x7f]', '_', stem)
    return (stem or 'converted-model')+'_meshmelt.step'


@router.get('/jobs/{job_id}/download/{artifact}')
def download(job_id:str,artifact:Literal['step','report','construction','source','original','cleaned','repair','import','log','smooth_report','source_check']):
    if artifact=='step':
        job=invoke(lambda:jobs.get(job_id))
        from converter_app.candidate_download import candidate_download
        if not candidate_download(job)['allowed']:
            reason=candidate_download(job).get('reason')
            raise HTTPException(409,reason or 'STEP is not ready for download. Wait for conversion to finish, or review the conversion result and log.')
    job=invoke(lambda:jobs.get(job_id))
    if artifact=='cleaned' and not job.get('cleaned_mesh_ready'):raise HTTPException(409,'No validated cleaned mesh is available; the original is preserved')
    folder=invoke(lambda:jobs.folder(job_id));names={'step':'candidate.step','report':'candidate.evaluation.json','construction':'candidate.construction.json','source':'source.stl','original':job.get('original_filename','source.stl'),'cleaned':'repaired.stl','repair':'repair-report.json','import':'import-report.json','log':'worker.log','smooth_report':'smooth-candidate.evaluation.json','source_check':'source-intersections.json'}
    path=folder/names[artifact]
    if not path.is_file():raise HTTPException(404,'Artifact is not ready')
    filename=step_download_filename(job.get('name')) if artifact=='step' else names[artifact]
    headers={}
    if artifact=='step':
        from converter_app.candidate_download import candidate_download
        decision=candidate_download(job)
        headers={'X-Meshmelt-Step-Validation':'warning' if decision['warning_required'] else 'passed'}
        if decision['warning_required']:headers['X-Meshmelt-Failed-Checks']=json.dumps(decision['failed_checks'])
    return FileResponse(path,filename=filename,media_type='application/octet-stream',headers=headers)


def step_export_allowed(job):
    from recovery.cad_export import classify
    if not (job.get('status') in ('complete','rejected') or (job.get('status')=='running' and job.get('export_complete') is True)) or job.get('source_intersections',{}).get('passed') is False:return False
    q=job.get('quality') or {}
    if q.get('acceptance',{}).get('accepted') is True and not (job.get('status')=='complete' or (job.get('status')=='running' and job.get('export_complete') is True)):return False
    criteria=q.get('criteria_policy','source_fidelity')
    if criteria not in ('source_fidelity','planar_source_fidelity','faceted_source_fidelity','smooth_reconstruction','smooth_primitives','smooth_user_intent','general_smooth'):return False
    if criteria=='smooth_user_intent':
        if not q.get('required_acceptance_checks'):return False
        try:SmoothIntent.model_validate(job.get('intent'))
        except ValueError:return False
    if criteria in ('smooth_reconstruction','smooth_primitives','general_smooth'):
        if q.get('reconstruction',{}).get('strategy') not in ('smooth_dome','smooth_primitives','radial_shell','mechanical_joint','general_smooth','section_fit','rounded_stock'):return False
        if not q.get('required_acceptance_checks'):return False
    if criteria in ('planar_source_fidelity','faceted_source_fidelity') and not q.get('required_acceptance_checks'):return False
    if criteria=='planar_source_fidelity' and q.get('representation',{}).get('classification')!='planar_mesh_reconstruction':return False
    if criteria=='faceted_source_fidelity' and q.get('representation',{}).get('classification')!='faithful_faceted_solid':return False
    return classify(q,job.get('policy'))['allowed']
