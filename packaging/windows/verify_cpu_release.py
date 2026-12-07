"""Verify the frozen CPU-reuse worker against a prior numerical report."""
from pathlib import Path
import argparse,hashlib,json,os,shutil,subprocess,time

def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('--exe',type=Path,required=True);parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--reference-report',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--intent-json',required=True)
    parser.add_argument('--require-c1-flanks',action='store_true');args=parser.parse_args()
    if args.output.exists():parser.error('Use a new output directory; previous evidence is immutable')
    args.output.mkdir(parents=True);source=args.source.resolve();before=digest(source)
    shutil.copy2(source,args.output/'source.stl');intent=json.loads(args.intent_json)
    env=os.environ.copy();env.pop('PYTHONPATH',None);env.pop('PYTHONHOME',None)
    env['PATH']=env.get('SystemRoot','C:/Windows')+'/System32'
    start=time.perf_counter()
    for action,options in [('prepare',[]),('convert',['--policy','analytic','--intent-json',json.dumps(intent)])]:
        result=subprocess.run([str(args.exe.resolve()),'--geometry-worker',action,str(args.output.resolve()),*options],
                              env=env,timeout=240,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        if result.returncode:raise RuntimeError(f'Frozen {action} exited {result.returncode}')
    quality=json.loads((args.output/'candidate.evaluation.json').read_text(encoding='utf8'))
    reference=json.loads(args.reference_report.read_text(encoding='utf8'))
    sections=('acceptance','fidelity','feature_evidence','step_quality','native_curve_consistency','topology_audit','warnings','required_acceptance_checks')
    equivalence={key:quality[key]==reference[key] for key in sections}
    assert all(equivalence.values()),equivalence
    assert quality['acceptance']['accepted'] and quality['acceptance']['native_curve_on_surface_within_bound']
    flank_summary=None
    if args.require_c1_flanks:
        operation=quality['flank_support_composition'];assert operation['status']=='applied'
        assert len(operation['groups'])==2
        for group in operation['groups']:
            assert group['output_faces']==1 and group['smoothing']['genuine_C1_profile']
            assert group['smoothing']['common_basis_control_hull_bound_mm']<=5e-7
        flank_summary={'status':'applied','faces_before':operation['before_faces'],'faces_after':operation['after_faces'],
                       'genuine_C1_flanks':2,'displacement_bounds_mm':[group['smoothing']['common_basis_control_hull_bound_mm'] for group in operation['groups']]}
    assert before==digest(source)==digest(args.output/'source.stl')==quality['source_sha256']
    assert (args.output/'candidate.display.json').is_file() and (args.output/'worker.log').stat().st_size>0
    preview_summary=None
    if args.require_c1_flanks:
        display_path=args.output/'candidate.display.json';display=json.loads(display_path.read_text(encoding='utf8'))
        analysis=json.loads((args.output/'candidate.analysis.json').read_text(encoding='utf8'))
        assert display_path.stat().st_size<=50*1024*1024,'Bolt preview exceeds reviewed size budget'
        assert display['tessellation_deflection_mm']==.025 and display['tessellation_angular_deflection_rad']==.3
        assert display['edge_source']=='brep_curves' and display['edge_positions']
        assert len(display['normals'])==len(display['positions']) and len(display['positions'])%3==0
        assert len(display['triangle_face_ids'])==len(display['indices'])//3
        assert set(display['triangle_face_ids'])<=set(analysis['faces'])
        assert min(display['indices'])>=0 and max(display['indices'])<len(display['positions'])//3
        preview_summary={'bytes':display_path.stat().st_size,'vertices':len(display['positions'])//3,
                         'triangles':len(display['indices'])//3,'cad_face_labels_preserved':True,
                         'linear_deflection_mm':.025,'angular_deflection_rad':.3,'edge_source':'brep_curves'}
    summary={'launcher_environment':'Windows PATH only; PYTHONPATH/PYTHONHOME removed',
             'total_prepare_convert_preview_seconds':time.perf_counter()-start,'conversion_seconds':quality['total_seconds'],
             'source_sha256':before,'step_sha256':digest(args.output/'candidate.step'),'step_bytes':(args.output/'candidate.step').stat().st_size,
             'acceptance':quality['acceptance'],'report_sections_exactly_equal':equivalence,
             'source_immutable':True,'preview_ready':True,'log_bytes':(args.output/'worker.log').stat().st_size}
    if flank_summary is not None:summary['flank_support_composition']=flank_summary
    if preview_summary is not None:summary['preview']=preview_summary
    (args.output/'verification.json').write_text(json.dumps(summary,indent=2),encoding='utf8');print(json.dumps(summary),flush=True)

if __name__=='__main__':main()
