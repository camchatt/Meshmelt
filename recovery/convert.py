"""Local mesh to validated mixed analytic STEP using the vendored MIT reconstructor.

python -m recovery.convert INPUT.stl OUTPUT.step --tolerance .01
"""
from __future__ import annotations
import argparse,json,sys,time,copy
from collections import Counter
from pathlib import Path
import numpy as np
from .errors import AdmittedFairReconstructionError




def region_samples(mesh,triangles):
    t=np.asarray(mesh.triangles)[triangles]
    return np.concatenate([t.reshape(-1,3),((t+np.roll(t,1,axis=1))/2).reshape(-1,3),t.mean(1)])


class UnsupportedAnalyticFit(RuntimeError):
    """A fitted primitive contradicts source interiors before kernel construction."""
    def __init__(self,report):
        self.report=report
        worst=max(report['regions'],key=lambda item:float('inf') if item['sample_max_mm'] is None else item['sample_max_mm'])
        deviation='a non-finite deviation' if worst['sample_max_mm'] is None else f"{worst['sample_max_mm']:.9g} mm"
        super().__init__(f"Unsupported analytic fit: {report['failed_region_count']} region(s) exceed "
                         f"the requested {report['requested_tolerance_mm']:.9g} mm source tolerance; "
                         f"region {worst['region']} ({worst['kind']}) reaches {deviation}. "
                         "Rejected before BRep construction; smooth recovery is unsupported.")


def check_analytic_source_fit(mesh,regions,tolerance):
    """Reject boundary-only analytic fits that cannot represent the mesh interiors.

    This is a necessary sampled precondition, never an acceptance certificate.
    Keep the full requested budget; ordinary tessellation sag below it is valid.
    """
    margin=max(1e-10,abs(float(tolerance))*1e-9)
    failures=[]
    for i,region in enumerate(regions):
        if region.kind not in ('cylinder','cone','sphere','torus'):continue
        errors=np.abs(region.prim.dist(region_samples(mesh,region.tris)))
        maximum=float(np.max(errors))
        if not np.isfinite(maximum) or maximum>tolerance+margin:
            failures.append({'region':i,'kind':region.kind,'source_triangles':len(region.tris),
                             'sample_max_mm':maximum if np.isfinite(maximum) else None,
                             'finite':bool(np.isfinite(maximum))})
    if failures:
        raise UnsupportedAnalyticFit({'status':'unsupported_analytic_fit','failed_region_count':len(failures),
            'requested_tolerance_mm':float(tolerance),'numerical_margin_mm':margin,
            'reason':'Fitted primitive exceeds source tolerance at vertices, edge midpoints, or triangle centroids',
            'regions':failures})


def retain_mesh_tolerance(seg,regions,tolerance):
    """Retain source planar patches where an analytic fit exceeds chord budget.

    Never calls these patches recovered curved CAD. The source and topology
    are unchanged; demotions and area are logged explicitly.
    """
    from mesh2cad.segment import Region
    from mesh2cad.fit import fit_plane
    out=[];demotions=[]
    for i,region in enumerate(regions):
        if region.kind=='plane':out.append(region);continue
        samples=region_samples(seg.m,region.tris)
        errors=np.abs(region.prim.dist(samples))
        if max(errors)<=.95*tolerance:
            out.append(region);continue
        replacement=[]
        for patch in sorted(region.patches):
            primitive=fit_plane(seg.V[seg.pverts[patch]])
            normal_sign=float(np.sign(primitive.n@seg.pnormal[patch]) or 1.)
            plane=Region('plane',primitive,{patch},normal_sign);plane.tris=seg.ptris[patch]
            replacement.append(plane)
        demotions.append({'original_region':i,'kind':region.kind,'parameters':region.prim.params(),
                          'reason':'analytic-to-chord sample deviation exceeds 95% of requested mesh tolerance',
                          'source_triangle_ids':region.tris.tolist(),'source_triangles':len(region.tris),
                          'source_area_mm2':float(seg.m.area_faces[region.tris].sum()),
                          'pre_demotion_surface_sample_max_mm':float(max(errors)),
                          'replacement_planar_patch_count':len(replacement)})
        out.extend(replacement)
    return out,demotions


def _convert_primary(mesh_path,step_path,tolerance=.01,policy='mesh',samples=20000,overwrite=False,progress=None,intent=None,runtime=None,strategy='auto',strategy_options=None,_context=None,_general_smooth=False,original_profiles=None,_validation_source=None):
    from mesh2cad.segment import Segmenter,load_mesh,flag_unresolved
    from mesh2cad.brep import Builder
    from .validation import validate,digest
    from .topology_audit import stl_audit,step_audit
    mesh_path=Path(mesh_path).resolve();step_path=Path(step_path).resolve()
    from .reconstruction import validate_strategy,select_strategy,reconstruct
    strategy,options=validate_strategy(strategy,strategy_options,policy,intent)
    if not np.isfinite(tolerance) or tolerance<=0:raise ValueError('tolerance must be finite and positive')
    if mesh_path==step_path:raise ValueError('source mesh cannot be overwritten')
    if step_path.exists() and not overwrite:raise FileExistsError('output exists; choose a new path or --overwrite')
    if intent is not None:
        from .thread_intent import validate_intent
        from .bolt_recovery import reconstruct_intent
        return reconstruct_intent(mesh_path,step_path,tolerance,validate_intent(intent,policy),progress,samples,runtime=runtime)
    reference=Path(_validation_source).resolve() if _validation_source is not None else mesh_path
    if _validation_source is not None and (not _general_smooth or strategy!='generic'):
        raise ValueError('Fit-mesh validation override requires the general generic fitter')
    before=digest(reference);fit_before=digest(mesh_path);step_path.parent.mkdir(parents=True,exist_ok=True);start=time.perf_counter()
    emit=progress or (lambda stage,message:None)
    emit('inspect','Reading source mesh')
    mesh=load_mesh(str(mesh_path));emit('fit','Finding planar and analytic surface regions')
    selected,evidence=select_strategy(mesh,strategy)
    if selected!='generic':
        return reconstruct(mesh_path,step_path,selected,options,evidence,emit,runtime,samples,
                           construction_search=policy=='analytic' and strategy=='auto' and not overwrite,
                           section_search=policy=='analytic' and strategy=='auto',original_profiles=original_profiles)
    emit('segment_init',f'Indexing {len(mesh.faces)} triangles and building planar patches')
    segment_options={'canonical_planar_corners':True} if _general_smooth else {}
    seg=Segmenter(mesh,verbose=True,**segment_options);seg.progress=emit
    regions=seg.run();flag_unresolved(seg,regions)
    freeform_before=dict(Counter(r.kind for r in regions));fit_warning=None
    if _general_smooth:
        emit('freeform','Fitting general disk-like unresolved patches with LSCM and bicubic B-splines')
        from mesh2cad.freeform import make_freeform
        regions=make_freeform(seg,regions,verbose=True)
        for region in regions:
            if region.tris is None:region.tris=np.concatenate([seg.ptris[p] for p in region.patches])
        flag_unresolved(seg,regions)
    if _context is not None:
        _context.update(generic=True,source_sha256=before,tolerance=float(tolerance),mesh=mesh.copy(),regions=copy.deepcopy(regions))
    original_counts=dict(Counter(r.kind for r in regions));demotions=[]
    if policy=='mesh':regions,demotions=retain_mesh_tolerance(seg,regions,tolerance)
    elif policy=='analytic':
        if _general_smooth:
            try:check_analytic_source_fit(mesh,regions,tolerance)
            except UnsupportedAnalyticFit as exc:
                if any(not r['finite'] for r in exc.report['regions']):raise
                fit_warning=exc.report
                emit('fit_warning','Analytic chord deviation exceeds target; retaining smooth support for independent final CAD checks')
        else:check_analytic_source_fit(mesh,regions,tolerance)
    flag_unresolved(seg,regions)
    evidence=None
    if _general_smooth and policy=='analytic' and reference==mesh_path:
        from .clean_auto import isolated_creases
        evidence=isolated_creases(mesh,regions)
        if evidence:
            for r in regions:
                r.unresolved=False
    emit('build','Constructing shared edges and sewing a BRep candidate')
    builder=Builder(mesh,regions,seg.tol,verbose=True);builder.progress=emit
    shape=builder.build_and_write(step_path)
    deliberate_ids=set(t for d in demotions for t in d['source_triangle_ids'])
    builder_ids=set(int(t) for fallback in builder.report['fallback_regions'] for t in regions[fallback['region']].tris)
    unresolved_ids={int(t) for r in regions if r.unresolved for t in r.tris}
    retained_facet_ids=builder_ids|unresolved_ids|deliberate_ids
    preserved_ids=deliberate_ids|builder_ids
    preserved_area=float(mesh.area_faces[list(preserved_ids)].sum()) if preserved_ids else 0.
    raw={'input':str(mesh_path),'output':str(step_path),'triangles':len(mesh.faces),'regions':len(regions),
         'original_surface_regions':original_counts,'surfaces':dict(Counter(r.kind for r in regions)),
         'tolerance':seg.tol,'requested_mesh_tolerance_mm':tolerance,'policy':policy,
         'unresolved_faces':sum(r.unresolved for r in regions),
         'unresolved_area_pct':100*float(sum(mesh.area_faces[r.tris].sum() for r in regions if r.unresolved))/mesh.area,
         'retained_facet_source_union_area_pct':100*float(mesh.area_faces[list(retained_facet_ids)].sum())/mesh.area if retained_facet_ids else 0.,
         'tolerance_demotions':demotions,'builder_fallback_source_area_pct':100*float(mesh.area_faces[list(builder_ids)].sum())/mesh.area if builder_ids else 0.,
         'preserved_source_patch_union_triangles':len(preserved_ids),'preserved_source_patch_union_area_pct':100*preserved_area/mesh.area,'tolerance_demoted_area_pct':100*sum(d['source_area_mm2'] for d in demotions)/mesh.area,
         'general_freeform_enabled':_general_smooth,'before_freeform_surface_regions':freeform_before,'analytic_source_fit_diagnostic':fit_warning,
         'analytic_source_area_pct':100*sum(float(mesh.area_faces[list(set(map(int,r.tris))-builder_ids)].sum()) for r in regions if r.kind in ('cylinder','cone','sphere','torus'))/mesh.area,
         'bspline_source_area_pct':100*sum(float(mesh.area_faces[list(set(map(int,r.tris))-builder_ids)].sum()) for r in regions if r.kind=='bspline')/mesh.area,
         'construction_seconds':time.perf_counter()-start,**builder.report}
    if evidence:raw['planar_evidence']=evidence
    raw_path=step_path.with_suffix('.construction.json')
    raw_path.write_text(json.dumps(raw,indent=2,default=lambda v:v.tolist() if hasattr(v,'tolist') else str(v)))
    # The serialized artifact is complete. Drop construction-only native state
    # before the mandatory independent import to avoid two live full models.
    del shape,builder
    import gc
    gc.collect()
    emit('validate','Reimporting STEP and measuring bidirectional surface fidelity')
    roundtrip=[];validation_timings={}
    validation_options={'reverse_budget':max(samples+1000,10000)} if _general_smooth else {}
    quality=validate(reference,step_path,tolerance,samples,upstream=raw,shape_observer=roundtrip.append,timings=validation_timings,**validation_options)
    quality['validation_timings_seconds']=validation_timings
    # Reuse the independent serialized STEP validation for the legacy construction
    # fields. Do not reopen the file or repeat validity/free-boundary checks.
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_FACE
    explorer=TopExp_Explorer(roundtrip[0],TopAbs_FACE);face_count=0
    while explorer.More():face_count+=1;explorer.Next()
    raw.update({key:quality['step_quality'][key] for key in ('closed_solid','valid','free_edges')})
    raw['faces']=face_count
    raw_path.write_text(json.dumps(raw,indent=2,default=lambda v:v.tolist() if hasattr(v,'tolist') else str(v)))
    emit('topology','Checking manifold edges, vertex links and source integrity')
    quality['topology_audit']={'mesh':stl_audit(reference),'step':step_audit(step_path,shape=roundtrip[0])}
    topo=quality['topology_audit']['step'];source_topo=quality['topology_audit']['mesh']['exact_coordinate_weld']
    quality['acceptance']['manifold_step_topology']=topo['free_boundary_edges']==0 and topo['nonmanifold_or_invalid_edge_uses']==0
    quality['acceptance']['exact_curve_on_surface_valid']=topo['exact_curve_on_surface_valid']
    quality['acceptance']['manifold_source_topology']=source_topo['boundary_edges']==0 and source_topo['nonmanifold_edges']==0 and source_topo['nonmanifold_vertex_links']==0
    quality['acceptance'].pop('zero_builder_fallback',None)
    quality['representation'].update({'policy':policy,'tolerance_demoted_region_count':len(demotions),
                                     'tolerance_demoted_area_pct':raw['tolerance_demoted_area_pct'],'builder_fallback_region_count':raw['faces_fallback'],
                                     'builder_fallback_source_area_pct':raw['builder_fallback_source_area_pct'],'preserved_source_patch_union_triangles':len(preserved_ids),
                                     'preserved_source_patch_union_area_pct':raw['preserved_source_patch_union_area_pct'],
                                     'classification':'mixed_analytic_and_explicit_planar_mesh_patches' if demotions or raw['faces_fallback'] else 'analytic_with_unresolved_planar_regions',
                                     'not_an_all_analytic_reconstruction':bool(demotions or raw['faces_fallback'] or raw['unresolved_faces'])})
    quality['acceptance']['source_immutable']=digest(reference)==before and digest(mesh_path)==fit_before
    wholly_planar=(set(original_counts)=={'plane'} and not (_general_smooth and raw['unresolved_faces']) and not demotions and raw['faces_fallback']==0
                   and set(quality['step_quality']['surface_type_counts'])=={'plane'})
    if wholly_planar:
        quality['criteria_policy']='planar_source_fidelity'
        quality['acceptance']['planar_reconstruction_supported']=True
        quality['representation'].update(classification='planar_mesh_reconstruction',
            description='Recovered planar CAD faces; no curved surfaces or original feature history claimed')
    required=[k for k in quality['acceptance'] if k!='accepted' and (policy=='mesh' or k!='exact_curve_on_surface_valid') and not (wholly_planar and k=='has_recovered_curved_faces')]
    quality['required_acceptance_checks']=required
    quality['acceptance']['accepted']=all(quality['acceptance'][k] for k in required)
    if runtime is not None and quality['acceptance']['accepted']:runtime['validated_shape']=roundtrip[0]
    quality['construction_report']=str(raw_path);quality['total_seconds']=time.perf_counter()-start
    report_path=step_path.with_suffix('.evaluation.json');report_path.write_text(json.dumps(quality,indent=2,default=str))
    print(json.dumps({'step':str(step_path),'evaluation':str(report_path),'acceptance':quality['acceptance'],
                      'step_surface_counts':quality['step_quality']['surface_type_counts'],
                      'mesh_to_step_max_mm':quality['fidelity']['mesh_to_step_proxy']['max_mm'],
                      'step_to_mesh_max_mm':quality['fidelity']['step_surface_to_mesh']['max_mm'],
                      'tolerance_demoted_area_pct':raw['tolerance_demoted_area_pct']},indent=2),flush=True)
    return quality


def convert_mesh(mesh_path,step_path,tolerance=.01,policy='mesh',samples=20000,overwrite=False,progress=None,intent=None,runtime=None,strategy='auto',strategy_options=None,allow_fallback=True,*,original_profiles=None):
    """Recover CAD, then bounded conforming carriers, then explicit facets.

    Learned mesh evidence remains advisory. It never grants acceptance or
    supplies geometry. Strict mesh policy retains its existing behavior.
    """
    from .cad_export import classify, apply_validation_policy
    from .faceted import recover_faceted
    overall_start=time.perf_counter();job_context={}
    if runtime is not None:runtime.pop('validated_shape',None)
    from .reconstruction import validate_strategy
    from .thread_intent import validate_intent
    from .validation import digest
    from pathlib import Path
    import shutil
    source=Path(mesh_path).resolve();output=Path(step_path).resolve()
    if policy not in ('analytic','mesh','faceted'):raise ValueError('Unknown conversion policy')
    if not np.isfinite(tolerance) or tolerance<=0:raise ValueError('tolerance must be finite and positive')
    if source==output:raise ValueError('source mesh cannot be overwritten')
    if output.exists() and not overwrite:raise FileExistsError('output exists; choose a new path or --overwrite')
    validate_strategy(strategy,strategy_options,policy,intent);validate_intent(intent,policy)
    if policy=='faceted':
        quality=recover_faceted(source,output,tolerance,samples,progress,runtime)
    else:
        try:
            quality=_convert_primary(source,output,tolerance,policy,samples,overwrite,progress,intent,runtime,strategy,strategy_options,_context=job_context,original_profiles=original_profiles)
        except (ValueError,RuntimeError) as exc:
            # Admitted fair-region integrity failure is fatal through this public
            # entry point as well; never replace it with conforming or facets.
            if isinstance(exc,AdmittedFairReconstructionError):raise
            if not (allow_fallback and policy=='analytic' and intent is None and strategy in ('auto','generic')):raise
            quality={'criteria_policy':'source_fidelity','acceptance':{'accepted':False},
                     'representation':{'classification':'reconstruction_failed'},
                     'reconstruction':{'status':'failed','message':str(exc)},
                     'error':{'type':type(exc).__name__,'message':str(exc)}}
            if isinstance(exc,UnsupportedAnalyticFit):quality['analytic_fit_preflight']=exc.report
            output.parent.mkdir(parents=True,exist_ok=True)
            output.with_suffix('.evaluation.json').write_text(json.dumps(quality,indent=2))
        apply_validation_policy(quality,policy)
        if (allow_fallback and policy=='analytic' and intent is None and strategy in ('auto','generic')
            and not quality['acceptance']['accepted'] and quality.get('strategy') not in ('smooth_dome','smooth_primitives','general_smooth') and not classify(quality)['allowed']):
            fallback={'attempted':True,'used':False,'reason':'smooth_candidate_rejected',
                      'smooth_acceptance':quality['acceptance'].copy()}
            # Keep the rejected smooth artifact and diagnostics before any fallback.
            smooth=output.with_name('smooth-'+output.name)
            for suffix in ('.step','.construction.json','.evaluation.json'):
                old=output.with_suffix(suffix);new=smooth.with_suffix(suffix)
                if old.is_file():shutil.copyfile(old,new)
            archived=quality.copy()
            archived['step']=str(smooth)
            archived['construction_report']=str(smooth.with_suffix('.construction.json'))
            smooth.with_suffix('.evaluation.json').write_text(json.dumps(archived,indent=2,default=str))
            fallback['smooth_evaluation']=str(smooth.with_suffix('.evaluation.json'))
            fallback['smooth_step']=str(smooth)
            # A bounded source-derived carrier attempt uses only this job's
            # generic segmentation. Rejected artifacts never replace the output.
            from .conforming import recover_conforming
            conforming=output.with_name('conforming-'+output.name)
            try:
                candidate=recover_conforming(source,conforming,tolerance,samples,progress,runtime,job_context)
                fallback['conforming_attempt']={'evaluation':str(conforming.with_suffix('.evaluation.json')),
                    'acceptance':candidate['acceptance'].copy(),'seconds':candidate['total_seconds']}
                if candidate['acceptance']['accepted']:
                    for suffix in ('.step','.construction.json','.evaluation.json'):
                        shutil.copyfile(conforming.with_suffix(suffix),output.with_suffix(suffix))
                    quality=candidate;quality['step']=str(output);quality['construction_report']=str(output.with_suffix('.construction.json'))
                    fallback.update(used=True,method='experimental_source_conforming')
            except (ValueError,RuntimeError) as exc:
                diagnostic={'acceptance':{'accepted':False},'strategy':'experimental_source_conforming',
                    'status':'declined','reason':str(exc),'error_type':type(exc).__name__,
                    'input_admission_changed':False,'source_sha256':digest(source)}
                conforming.with_suffix('.evaluation.json').write_text(json.dumps(diagnostic,indent=2))
                fallback['conforming_attempt']={'evaluation':str(conforming.with_suffix('.evaluation.json')),'reason':str(exc),'status':'declined'}
                if runtime is not None:runtime.pop('validated_shape',None)
            try:
                candidate=None if fallback['used'] else recover_faceted(source,output,tolerance,samples,progress,runtime)
                if candidate is not None:fallback['faceted_seconds']=candidate['total_seconds']
                if candidate is not None and candidate['acceptance'].get('exact_curve_on_surface_valid') is not True:
                    candidate['acceptance']['accepted']=False
                    candidate.setdefault('required_acceptance_checks',[]).append('exact_curve_on_surface_valid')
                if candidate is None:pass
                elif candidate['acceptance']['accepted']:
                    fallback['used']=True;quality=candidate
                else:
                    fallback['unavailable_reason']='Faceted candidate did not pass all required checks'
                    fallback['faceted_acceptance']=candidate['acceptance']
            except (ValueError,RuntimeError) as exc:
                fallback['unavailable_reason']=str(exc)
            if not fallback['used']:
                # Restore the rejected smooth result, never label it as faceted.
                for suffix in ('.step','.construction.json','.evaluation.json'):
                    old=smooth.with_suffix(suffix);new=output.with_suffix(suffix)
                    # Preserve any diagnostic artifact actually changed by the
                    # failed fallback before restoring the smooth counterpart.
                    if new.is_file() and (not old.is_file() or digest(new)!=digest(old)):
                        rejected=output.with_name('faceted-rejected-'+output.name).with_suffix(suffix)
                        shutil.copyfile(new,rejected)
                        if suffix=='.evaluation.json':fallback['faceted_evaluation']=str(rejected)
                    if old.is_file():shutil.copyfile(old,new)
                    else:new.unlink(missing_ok=True)
                if runtime is not None:runtime.pop('validated_shape',None)
            quality['automatic_fallback']=fallback
    try:
        from .mesh_learning import mesh_advice
        import trimesh
        quality['mesh_learning']=mesh_advice(trimesh.load(str(source),force='mesh',process=True))
    except Exception as exc:
        quality['mesh_learning']={'status':'unavailable','reason':str(exc),'authority':'advisory only'}
    from .cad_export import classify, apply_validation_policy
    if (policy=='analytic' and strategy=='auto' and intent is None
            and (quality.get('strategy') in ('general_smooth','construction_replay')
                 or quality.get('reconstruction',{}).get('status')=='failed')):
        try:
            import trimesh
            discovery_mesh=trimesh.load(source,force='mesh',process=True)
            if len(discovery_mesh.faces)<=60000:
                from .opening_refit.discovery import discover
                evidence=discover(discovery_mesh,max_triangles=60000)
                evidence.update(source_sha256=digest(source),geometry_changed=False)
                quality['feature_discovery']=evidence
        except Exception as exc:
            quality['feature_discovery']={'status':'unavailable','reason':str(exc),'geometry_changed':False}
    apply_validation_policy(quality,policy)
    quality['download']=classify(quality,policy)
    quality['source_sha256']=digest(source)
    quality['total_seconds']=time.perf_counter()-overall_start
    output.with_suffix('.evaluation.json').write_text(json.dumps(quality,indent=2,default=str))
    return quality


from .automatic_fallback import install as _install_automatic_fallback
convert_mesh=_install_automatic_fallback(convert_mesh)

def main():
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('mesh',type=Path);parser.add_argument('output',type=Path)
    parser.add_argument('--tolerance',type=float,default=.01);parser.add_argument('--policy',choices=['mesh','analytic','faceted'],default='mesh')
    parser.add_argument('--samples',type=int,default=20000);parser.add_argument('--overwrite',action='store_true')
    args=parser.parse_args();quality=convert_mesh(args.mesh,args.output,args.tolerance,args.policy,args.samples,args.overwrite)
    return 0 if quality['acceptance']['accepted'] else 2

if __name__=='__main__':raise SystemExit(main())
