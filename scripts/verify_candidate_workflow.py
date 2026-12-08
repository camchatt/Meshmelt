"""Black-box private EXE heldout workflow; independent reference-CAD edit probes."""
import argparse,hashlib,json,os,re,shutil,signal,subprocess,sys,time,urllib.request,urllib.error
from pathlib import Path

def digest(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def run_probe_command(command,log,timeout):
    options={'creationflags':subprocess.CREATE_NO_WINDOW|subprocess.CREATE_NEW_PROCESS_GROUP} if os.name=='nt' else {'start_new_session':True}
    process=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT,**options)
    try:return process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name=='nt':
            taskkill=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32/taskkill.exe'
            subprocess.run([str(taskkill),'/PID',str(process.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW,check=False)
        else:os.killpg(process.pid,signal.SIGKILL)
        process.wait(timeout=15)
        raise TimeoutError(f'Independent edit probe exceeded explicit {timeout:g}s QA budget; partial artifacts and trace retained')


def main():
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('--exe',type=Path,required=True)
    parser.add_argument('--manifest',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--splits',nargs='+',default=['owned_locked_holdout','locked_holdout','reserve'])
    parser.add_argument('--cases',nargs='*');parser.add_argument('--deadline',type=int,default=900)
    parser.add_argument('--edit-deadline',type=float,default=300);parser.add_argument('--conversion-only',action='store_true');parser.add_argument('--reuse-input-import',action='store_true')
    args=parser.parse_args()
    if args.edit_deadline<=0:parser.error('Edit deadline must be positive')
    root=args.output.resolve()
    if root.exists():raise FileExistsError('Preserve prior evidence; use a fresh output')
    root.mkdir(parents=True);profile=root/'profile';profile.mkdir()
    protocol=json.loads(args.manifest.read_text(encoding='utf-8'))
    selected=[c for c in protocol['cases'] if c['split'] in args.splits and (not args.cases or c['id'] in args.cases)]
    if not selected:raise ValueError('No selected cases')
    environment=os.environ.copy()
    for key in list(environment):
        if key in ('PYTHONPATH','PYTHONHOME') or key.startswith('MESH_TO_CAD_'):environment.pop(key,None)
    environment['PATH']=environment.get('SystemRoot','C:/Windows')+'/System32'
    results=[];process=None;token=None;started=time.perf_counter();base=None
    def request(path,body=None,headers=None):
        data=json.dumps(body).encode() if body is not None else None
        req=urllib.request.Request(base+path,data=data,headers={'Content-Type':'application/json',**(headers or {})})
        with urllib.request.urlopen(req,timeout=30) as response:return response.read()
    def wait(job_id):
        until=time.monotonic()+args.deadline
        while time.monotonic()<until:
            job=json.loads(request('/api/mesh/jobs/'+job_id))
            if job['status'] not in ('preparing','running'):return job
            time.sleep(.2)
        raise TimeoutError('Normal worker exceeded per-stage deadline')
    def save():
        (root/'results.json').write_text(json.dumps({'executable':str(args.exe.resolve()),'executable_sha256':digest(args.exe),
            'manifest_sha256':digest(args.manifest),'selected_cases':len(selected),'completed_cases':len(results),
            'scope':'Actual extracted portable HTTP API and isolated frozen worker; independent evaluator outside executable',
            'seconds':time.perf_counter()-started,'results':results},indent=2,default=str),encoding='utf-8')
    with (root/'launcher.log').open('wb') as log:
        try:
            process=subprocess.Popen([str(args.exe.resolve()),'--no-browser','--data-dir',str(profile)],cwd=args.exe.resolve().parent,
                env=environment,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            runtime=profile/'desktop-runtime.json';until=time.monotonic()+60
            while not runtime.is_file():
                if process.poll() is not None:raise RuntimeError('Candidate exited before startup')
                if time.monotonic()>until:raise TimeoutError('Frozen startup deadline')
                time.sleep(.2)
            info=json.loads(runtime.read_text(encoding='utf-8'));base='http://127.0.0.1:'+str(info['port'])
            while True:
                try:html=request('/').decode();break
                except OSError:
                    if time.monotonic()>until:raise
                    time.sleep(.2)
            token=json.loads(re.search(r'window.meshToCadSession=("[^"\r\n]+")',html).group(1))
            (root/'desktop-status.json').write_bytes(request('/api/desktop/status'))
            from recovery.editability import exercise_step
            evaluator=Path(exercise_step.__code__.co_filename).resolve()
            shutil.copy2(evaluator,root/'evaluator-editability.py')
            (root/'evaluator-provenance.json').write_text(json.dumps({'path':str(evaluator),'sha256':digest(root/'evaluator-editability.py'),'runtime_source_frozen_separately':True},indent=2),encoding='utf-8')
            for case in selected:
                row={'id':case['id'],'family':case['family'],'split':case['split'],'triangles':case['triangles'],
                     'accepted':False,'all_edits_passed':False};results.append(row);case_start=time.perf_counter()
                folder=root/case['id'];folder.mkdir()
                try:
                    source=Path(case['source']);reference=Path(case['reference']) if case.get('reference') else None
                    if reference is None and not args.conversion_only:raise ValueError('Independent reference CAD required for edit qualification')
                    if digest(source)!=case['source_sha256'] or (reference is not None and digest(reference)!=case['reference_sha256']):raise ValueError('Frozen input/reference hash changed')
                    blob=source.read_bytes();boundary='MeshmeltPrivateCandidateBoundary'
                    payload=('--'+boundary+'\r\nContent-Disposition: form-data; name="file"; filename="input.stl"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()+blob+('\r\n--'+boundary+'--\r\n').encode()
                    req=urllib.request.Request(base+'/api/mesh/jobs',data=payload,headers={'Content-Type':'multipart/form-data; boundary='+boundary})
                    with urllib.request.urlopen(req,timeout=30) as response:uploaded=json.load(response)
                    ready=wait(uploaded['id']);row['prepare_status']=ready['status']
                    row['constraints']={'under_public_cad_triangle_cap':case['triangles']<=500000,'under_faceted_input_cap':case['triangles']<=50000,
                        'repair_ready':ready.get('repair',{}).get('status')=='ready','source_watertight':ready.get('source_info',{}).get('health',{}).get('watertight')}
                    row['constraints']['under_upload_byte_cap']=len(blob)<=50*1024*1024
                    row['input_qualifies']=all(row['constraints'].get(key) is True for key in ('under_public_cad_triangle_cap','repair_ready','source_watertight','under_upload_byte_cap'))
                    if ready['status']!='ready':raise RuntimeError(ready.get('error','Preparation failed'))
                    row['original_immutable']=request('/api/mesh/jobs/'+ready['id']+'/download/original')==blob
                    converted=json.loads(request('/api/mesh/jobs/'+ready['id']+'/convert',{'policy':'analytic','strategy':'auto','tolerance_mm':.01}))
                    job=wait(converted['id']);row.update(job_id=job['id'],status=job['status'])
                    quality=job.get('quality') or {};row.update(criteria=quality.get('criteria_policy','source_fidelity'),checks=quality.get('acceptance'),
                        representation=quality.get('representation'),accepted=job['status']=='complete' and quality.get('acceptance',{}).get('accepted') is True)
                    (folder/'job.json').write_text(json.dumps(job,indent=2),encoding='utf-8')
                    if not row['accepted']:
                        try:request('/api/mesh/jobs/'+job['id']+'/download/step')
                        except urllib.error.HTTPError as exc:row['rejected_export_blocked']=exc.code==409
                        else:row['rejected_export_blocked']=False
                        raise RuntimeError(job.get('error') or 'Candidate rejected')
                    step=folder/'candidate.step';step.write_bytes(request('/api/mesh/jobs/'+job['id']+'/download/step'))
                    row['download_hash_matches']=digest(step)==quality['step_sha256']
                    display=json.loads(request('/api/mesh/jobs/'+job['id']+'/display/candidate'));row['preview_ready']=bool(display.get('positions'))
                    if args.conversion_only:
                        row['edit_probe_status']='Not evaluated: conversion-only protocol, no authoritative reference CAD'
                        row['seconds']=time.perf_counter()-case_start;save()
                        print(row['id'],'accepted',row['accepted'],'conversion-only',round(row['seconds'],2),'seconds',flush=True)
                        continue
                    edit_folder=folder/'edits'
                    command=[sys.executable,'-u','-m','scripts.editability_probe','--step',str(step),'--reference',str(reference),'--output',str(edit_folder),'--evaluator',str(root/'evaluator-editability.py')]
                    if args.reuse_input_import:command.append('--reuse-input-import')
                    support=args.exe.resolve().parents[2]/'source'
                    if (support/'recovery/occ_tools.py').is_file():command.extend(['--support-source',str(support)])
                    with (folder/'edit-worker.log').open('wb') as edit_log:edit_code=run_probe_command(command,edit_log,args.edit_deadline)
                    if edit_code!=0:raise RuntimeError(f'Independent edit worker exited {edit_code}; see retained edit-worker.log')
                    edits=json.loads((edit_folder/'editability.json').read_text(encoding='utf-8'))
                    row['edit_operations']=edits['operations'];row['all_edits_passed']=all(x['passed'] for x in edits['operations'])
                    row['boolean_edits_passed']=all(x['passed'] for x in edits['operations'] if x['operation']!='fillet_straight_edge')
                    row['step_path']=str(step);row['reference']=str(reference)
                except Exception as exc:row['error']=str(exc)
                row['seconds']=time.perf_counter()-case_start;save()
                print(row['id'],'accepted',row['accepted'],'all_edits',row['all_edits_passed'],round(row['seconds'],2),'seconds',flush=True)
        finally:
            save()
            if process is not None and process.poll() is None:
                try:
                    if token:request('/api/desktop/quit',{}, {'X-Mesh-To-Cad-Session':token});process.wait(timeout=30)
                except Exception:process.terminate();process.wait(timeout=15)
    print('Frozen evidence saved',root,flush=True)

if __name__=='__main__':main()
