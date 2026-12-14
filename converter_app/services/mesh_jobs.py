"""Bounded local mesh jobs; geometry runs in a separate compatible interpreter."""
from __future__ import annotations
import json,os,re,subprocess,threading,uuid,time,sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from converter_app.config import REPO_ROOT,DATA_DIR
from converter_app.atomic_json import write_json_atomic
from .worker_process import configured_timeout, event, wait_worker

MAX_CAD_TRIANGLES=500000

class MeshBusyError(RuntimeError):pass

class MeshJobs:
    def __init__(self,root=None,python=None,timeout_seconds=None):
        self.timeout_seconds=configured_timeout(timeout_seconds)
        self.root=Path(root or DATA_DIR/'mesh-jobs');self.root.mkdir(parents=True,exist_ok=True)
        self.frozen=bool(getattr(sys,'frozen',False))
        self.python=Path(sys.executable) if self.frozen else Path(python or os.environ.get('MESH_TO_CAD_CONVERTER_PYTHON',sys.executable))
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='mesh-converter');self.lock=threading.Lock();self.active=None;self.process=None;self.process_job=None;self.closing=False
        self.cancelled={};self.current_project=None;self.project_revision=0;self.project_lock=threading.Lock()
        for metadata in self.root.glob('*/job.json'):
            try:
                job=json.loads(metadata.read_text(encoding='utf8'))
                if job.get('status') in ('preparing','running'):
                    job.update(status='failed',error='Interrupted when the local server restarted. The source is preserved; start a new conversion.')
                    self._write(metadata.parent,job)
            except (ValueError,OSError):pass
    def close(self):
        with self.project_lock:
            with self.lock:
                self.closing = True
            self.cancel_active('Meshmelt quit. Your original file is saved.')
        self.pool.shutdown(wait=True)
    def project(self):
        with self.lock:return {'job_id':self.current_project,'revision':self.project_revision}
    def cancel_active(self,reason='Replaced by a new project'):
        with self.lock:
            previous=self.active
            if previous:self.cancelled[previous]=reason
            process=self.process if self.process_job==previous else None
            self.active=None
        if process and process.poll() is None:
            process.terminate()
            try:process.wait(timeout=5)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
        return previous
    def cancel(self, job_id):
        with self.project_lock:
            job = self.get(job_id)
            with self.lock:
                if self.current_project != job_id or self.active != job_id:
                    raise MeshBusyError('This job is no longer running.')
            self.cancel_active('Job cancelled. Your original file is saved.')
            parent_id = job.get('parent_job_id')
            if parent_id:
                with self.lock:
                    self.current_project = parent_id
                    self.project_revision += 1
            return self.project()

    def new_project(self):
        with self.project_lock:
            self.cancel_active()
            with self.lock:
                self.current_project=None;self.project_revision+=1
                return {'job_id':None,'revision':self.project_revision}
    def available(self):return self.python.is_file()
    def folder(self,job_id):
        if not re.fullmatch(r'[a-f0-9]{32}',job_id):raise KeyError('Job not found')
        path=self.root/job_id
        if not (path/'job.json').is_file():raise KeyError('Job not found')
        return path
    def _write(self,folder,value):
        write_json_atomic(folder/'job.json',value)
    def get(self,job_id):
        folder=self.folder(job_id);job=json.loads((folder/'job.json').read_text(encoding='utf8'))
        progress=folder/'progress.json'
        if progress.is_file():
            try:job['progress']=json.loads(progress.read_text(encoding='utf8'))
            except (ValueError,OSError):pass
        for key,file in [('source_info','source-info.json'),('quality','candidate.evaluation.json'),('import_report','import-report.json'),('repair','repair-report.json'),('source_intersections','source-intersections.json')]:
            if (folder/file).is_file():
                try:job[key]=json.loads((folder/file).read_text(encoding='utf8'))
                except (ValueError,OSError):pass
        job['source_preview_ready'] = (folder/'source.display.json').is_file()
        job['candidate_preview_ready'] = (
            (folder/'candidate.display.json').is_file() and (folder/'candidate.analysis.json').is_file()
        )
        from converter_app.candidate_download import candidate_download
        download=candidate_download(job)
        job['step_download_ready']=bool(download['allowed'] and (folder/'candidate.step').is_file())
        job['step_download']={**download,'allowed':job['step_download_ready']}
        if job.get('quality'):job['quality']['download']=job['step_download']
        if job.get('status')=='rejected':job['error']=download['reason']
        job['step_ready']=(folder/'candidate.step').is_file();job['report_ready']=(folder/'candidate.evaluation.json').is_file()
        job['step_size_bytes']=(folder/'candidate.step').stat().st_size if job['step_ready'] else None
        job['working_preview_ready']=(folder/'working.display.json').is_file()
        job['cleaned_mesh_ready']=(folder/'repaired.stl').is_file() and job.get('repair',{}).get('status')=='ready'
        return job
    def create(self,data,name,intent=None):
        from recovery.thread_intent import validate_intent
        intent=validate_intent(intent,'analytic')
        if not data:raise ValueError('Choose a nonempty mesh file')
        if len(data)>50*1024*1024:raise ValueError('Mesh exceeds the 50 MB limit')
        extension=Path(name).suffix.lower()
        if extension not in ('.stl','.obj','.3mf'):raise ValueError('Choose an STL, OBJ or 3MF file')
        with self.project_lock:
            self.cancel_active()
            with self.lock:
                if self.closing:raise MeshBusyError('The local app is shutting down')
                job_id=uuid.uuid4().hex;folder=self.root/job_id;folder.mkdir()
                safe_name=Path(name.replace('\\','/')).name[:180]
                (folder/('original'+extension)).write_bytes(data)
                job={'id':job_id,'name':safe_name,'source_format':extension[1:],'original_filename':'original'+extension,'status':'preparing','policy':None,'tolerance_mm':.01,'created_at':time.time(),'started_at':time.time(),'error':None}
                if intent is not None:job.update(policy='analytic',intent=intent)
                self._write(folder,job);self.active=job_id;self.current_project=job_id;self.project_revision+=1;self.pool.submit(self._run,job_id,'prepare')
        return job
    def convert(self,job_id,policy,tolerance,intent=None,strategy='auto',strategy_options=None):
        from recovery.thread_intent import validate_intent
        from recovery.reconstruction import validate_strategy
        intent=validate_intent(intent,policy)
        strategy,options=validate_strategy(strategy,strategy_options,policy,intent)
        with self.project_lock:
            source=self.get(job_id)
            with self.lock:
                if self.current_project!=job_id:raise MeshBusyError('This project was replaced; open the current model')
                if self.active:raise MeshBusyError('A local job is already running. Please wait for it to finish.')
                if source['status'] not in ('ready','complete','rejected','failed'):raise ValueError('Wait for mesh inspection first')
                if source.get('source_intersections',{}).get('passed') is False:raise ValueError(source['source_intersections']['message'])
                if source.get('repair',{}).get('status','ready')!='ready':raise ValueError('Mesh repair is incomplete. Resolve the defects listed in the repair report first.')
                if source.get('source_info',{}).get('health',{}).get('triangles',0)>MAX_CAD_TRIANGLES:raise ValueError('Mesh imported successfully, but CAD recovery currently supports at most 500,000 triangles. Download the cleaned mesh or reduce a copy before converting.')
                # Every conversion is a new candidate job. Never overwrite a source or candidate.
                new_id=uuid.uuid4().hex;folder=self.root/new_id;folder.mkdir()
                old=self.folder(job_id)
                for file in ('source.stl','imported.stl','repaired.stl','source.display.json','working.display.json','source-info.json','import-report.json','repair-report.json','source-intersections.json',source.get('original_filename','original.stl')):
                    if (old/file).is_file():(folder/file).write_bytes((old/file).read_bytes())
                job={**{k:source[k] for k in ('name','created_at')},'id':new_id,'parent_job_id':job_id,'status':'running','policy':policy,'tolerance_mm':tolerance,'intent':intent,'started_at':time.time(),'error':None}
                job.update(strategy=strategy,strategy_options=options.model_dump())
                for key in ('source_format','original_filename'):
                    if key in source:job[key]=source[key]
                self._write(folder,job);self.active=new_id;self.current_project=new_id;self.project_revision+=1;self.pool.submit(self._run,new_id,'convert')
        return job
    def _run(self,job_id,action):
        folder=self.folder(job_id);job=json.loads((folder/'job.json').read_text(encoding='utf8'))
        process=None
        try:
            if job_id in self.cancelled:raise RuntimeError(self.cancelled[job_id])
            if not self.available():raise RuntimeError('Converter runtime is missing. Re-extract the complete package.')
            environment=os.environ.copy();environment['PYTHONUNBUFFERED']='1'
            if self.frozen:
                environment.pop('PYTHONPATH',None)
                environment.pop('PYTHONHOME',None)
                command=[str(self.python),'--geometry-worker',action,str(folder)]
            else:
                environment['PYTHONPATH']=str(REPO_ROOT)
                bootstrap=environment.get('MESH_TO_CAD_CONVERTER_BOOTSTRAP')
                if bootstrap:
                    bootstrap_path=Path(bootstrap).resolve()
                    if not bootstrap_path.is_file():raise RuntimeError('Configured local converter bootstrap is missing')
                    command=[str(self.python),'-u',str(bootstrap_path),'--module','recovery.browser_worker',action,str(folder)]
                else:
                    command=[str(self.python),'-u','-m','recovery.browser_worker',action,str(folder)]
            if action=='convert':command+=['--policy',job['policy'],'--tolerance',str(job['tolerance_mm'])]
            if action=='convert':command+=['--strategy',job.get('strategy','auto'),'--strategy-options-json',json.dumps(job.get('strategy_options',{}),allow_nan=False,separators=(',',':'))]
            if action=='convert' and job.get('intent') is not None:
                command+=['--intent-json',json.dumps(job['intent'],allow_nan=False,separators=(',',':'))]
            with (folder/'worker.log').open('ab', buffering=0) as log:
                event(log,'START',f'action={action}; timeout_seconds={self.timeout_seconds or 0}')
                if self.closing:raise RuntimeError('Local server is shutting down; source preserved')
                with self.lock:
                    if job_id in self.cancelled or self.closing:raise RuntimeError(self.cancelled.get(job_id,'Local app is shutting down'))
                    process=subprocess.Popen(command,cwd=DATA_DIR if self.frozen else REPO_ROOT,env=environment,stdout=log,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
                    self.process=process;self.process_job=job_id
                code=wait_worker(process,folder,log,self.timeout_seconds)
                completed=subprocess.CompletedProcess(command,code)
            if completed.returncode not in (0,2):
                tail=(folder/'worker.log').read_text(encoding='utf8',errors='replace')[-3000:]
                raise RuntimeError('Mesh processing failed. '+tail)
            job['status']='ready' if action=='prepare' else ('complete' if completed.returncode==0 else 'rejected')
            if completed.returncode==2:
                from converter_app.candidate_download import candidate_download
                report=folder/'candidate.evaluation.json'
                try:quality=json.loads(report.read_text(encoding='utf8'))
                except (ValueError,OSError):quality=None
                job['error']=candidate_download({**job,'quality':quality})['reason']
        except Exception as exc:
            job['status']='failed';job['error']=str(exc)
            with (folder/'worker.log').open('ab',buffering=0) as log:event(log,'ERROR',str(exc))
        finally:
            with self.lock:
                cancellation = self.cancelled.pop(job_id, None)
                if cancellation:
                    job.update(status='cancelled', error=cancellation)
                job['finished_at'] = time.time()
                try:
                    self._write(folder, job)
                finally:
                    if self.process is process:
                        self.process = None
                        self.process_job = None
                    if self.active == job_id:
                        self.active = None
