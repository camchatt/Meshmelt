"""Bounded STL conversion benchmarks reusing the repository's exact CAD fixtures."""
from pathlib import Path
import argparse,hashlib,json,os,subprocess,sys,time
import numpy as np
import trimesh
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.StlAPI import StlAPI_Writer
from recovery.occ_tools import read_step,solid_checks,bbox_diag

APP=Path(__file__).resolve().parents[1]

def digest(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def generate(folder,cad_fixtures,catalog):
    truth=json.loads((cad_fixtures/'ground_truth_manifest.json').read_text(encoding='utf-8'))['fixtures']
    records=[]
    for case in catalog['cases']:
        reference=cad_fixtures/(case['fixture']+'.step');before=digest(reference)
        shape=read_step(reference);checks=solid_checks(shape);expected=truth[case['fixture']]
        _,bounds=bbox_diag(shape)
        np.testing.assert_allclose(bounds[1]-bounds[0],expected['bbox_size_mm'],atol=1e-5,rtol=0)
        np.testing.assert_allclose(checks['volume'],expected['volume_mm3'],atol=1e-5,rtol=1e-8)
        if not checks['closed_solid']:raise ValueError('Invalid reference fixture: '+case['fixture'])
        target=folder/case['id'];target.mkdir(parents=True)
        path=target/'source.stl'
        BRepMesh_IncrementalMesh(shape,.001,False,.1,True)
        writer=StlAPI_Writer();writer.ASCIIMode=False
        if not writer.Write(shape,str(path)):raise RuntimeError('Fixture STL export failed')
        mesh=trimesh.load(path,force='mesh',process=True)
        if case.get('remove_first_triangle'):
            trimesh.Trimesh(mesh.vertices,mesh.faces[1:],process=False).export(path)
            mesh=trimesh.load(path,force='mesh',process=True)
        if digest(reference)!=before:raise RuntimeError('Reference STEP was modified')
        records.append({**case,'source_sha256':digest(path),'triangles':len(mesh.faces),
                        'reference_sha256':before,'expected_bbox_mm':expected['bbox_size_mm'],
                        'expected_volume_mm3':expected['volume_mm3'],'reference_unchanged':True})
    return records

def run(folder,records,policies,timeout):
    results=[]
    for case in records:
        source=folder/case['id']/'source.stl'
        for policy in policies:
            output=folder/case['id']/policy;output.mkdir()
            start=time.perf_counter()
            with (output/'worker.log').open('wb') as log:
                try:
                    child=subprocess.run([sys.executable,'-m','recovery.convert',str(source),str(output/'candidate.step'),
                                          '--policy',policy,'--samples','20000'],cwd=APP,stdout=log,stderr=log,
                                         timeout=timeout,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
                    status='finished';exit_code=child.returncode
                except subprocess.TimeoutExpired:status='timeout';exit_code=None
            result={'id':case['id'],'policy':policy,'role':case['role'],'status':status,'exit_code':exit_code,
                    'seconds':time.perf_counter()-start,'triangles':case['triangles'],
                    'source_sha256':case['source_sha256'],'source_immutable':digest(source)==case['source_sha256'],
                    'external_cad_interop':'not run by this benchmark'}
            report=output/'candidate.evaluation.json'
            if report.is_file():
                quality=json.loads(report.read_text(encoding='utf-8'))
                result.update(accepted=quality['acceptance']['accepted'],acceptance=quality['acceptance'],
                              cad_faces=sum(quality['step_quality']['surface_type_counts'].values()),
                              forward_max_mm=quality['fidelity']['mesh_to_step_proxy']['max_mm'],
                              reverse_max_mm=quality['fidelity']['step_surface_to_mesh']['max_mm'],
                              step_bytes=(output/'candidate.step').stat().st_size)
                result['bbox_delta_vs_reference_mm']=float(np.max(abs(np.ptp(np.asarray(quality['step_quality']['bbox_mm']),axis=0)-case['expected_bbox_mm'])))
                if case['role']!='negative-control':
                    result['volume_relative_error_vs_reference']=abs(quality['step_quality']['volume']-case['expected_volume_mm3'])/case['expected_volume_mm3']
                if 'expected_accepted' in case:result['expected_outcome_met']=result['accepted']==case['expected_accepted']
            if 'expected_accepted' in case:
                result['expected_outcome_met']=result.get('accepted')==case['expected_accepted']
            results.append(result);print(json.dumps(result),flush=True)
            (folder/'results.json').write_text(json.dumps({'results':results},indent=2),encoding='utf-8')
    return results

def main():
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--cad-fixtures',type=Path,required=True,help='Directory containing the exact reference STEP files and ground_truth_manifest.json')
    parser.add_argument('--policies',nargs='+',choices=['analytic','mesh'],default=['analytic','mesh'])
    parser.add_argument('--cases',nargs='+')
    parser.add_argument('--timeout',type=float,default=120)
    parser.add_argument('--generate-only',action='store_true')
    args=parser.parse_args()
    if args.timeout<=0 or not np.isfinite(args.timeout):parser.error('Use a finite positive timeout')
    if args.output.exists():parser.error('Choose a new output directory; benchmark history is immutable')
    args.output.mkdir(parents=True)
    catalog=json.loads((APP/'benchmarks/catalog.json').read_text(encoding='utf-8'))
    if args.cases:
        unknown=set(args.cases)-{x['id'] for x in catalog['cases']}
        if unknown:parser.error('Unknown cases: '+','.join(sorted(unknown)))
        catalog['cases']=[x for x in catalog['cases'] if x['id'] in args.cases]
    records=generate(args.output,args.cad_fixtures,catalog)
    (args.output/'inputs.json').write_text(json.dumps({'cases':records,'proxy_deflection_mm':.001},indent=2),encoding='utf-8')
    if not args.generate_only:
        results=run(args.output,records,args.policies,args.timeout)
        if any(not x['source_immutable'] or 'accepted' not in x or x.get('expected_outcome_met') is False for x in results):raise SystemExit(1)

if __name__=='__main__':main()
