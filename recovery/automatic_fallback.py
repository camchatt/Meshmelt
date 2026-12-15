"""Validated planar fallback for default Smooth conversion.

The original converter remains responsible for its supported smooth methods.
A rejected default attempt may use planar CAD only after independent full-source
and original-reference checks. No source repair or admission rule is bypassed.
"""
from pathlib import Path
from functools import wraps
import copy,json,shutil,time


def _write(path,value):
    Path(path).write_text(json.dumps(value,indent=2,default=str))


def recover_automatic_faceted(source,output,target,samples,progress=None,runtime=None,original_reference=None):
    from .faceted import recover_faceted,REQUIRED_CHECKS
    from .validation import digest,validate
    from .mesh_intersections import check_source_file
    from .cad_export import classify
    source=Path(source);output=Path(output);emit=progress or (lambda *args:None)
    before=digest(source)
    preflight=check_source_file(source,output.parent/'source-intersections.json',emit)
    if not preflight.get('passed'):
        raise ValueError('Automatic planar CAD fallback requires complete source surface-crossing checks: '+preflight.get('message','not passed'))
    private_runtime={}
    emit('faceted_build','Smooth fitting did not pass; building a separately validated planar CAD fallback')
    quality=recover_faceted(source,output,target,samples,emit,private_runtime)
    shape=private_runtime.get('validated_shape')
    # Native rc26 faceted conversion already measures the complete source,
    # including reduced copies. Refuse a proxy-only report from any adapter.
    if (quality.get('source_sha256')!=before or Path(quality.get('source','')).resolve()!=source.resolve()
            or quality.get('target_tolerance_mm')!=target):
        raw=json.loads(output.with_suffix('.construction.json').read_text())
        quality=validate(source,output,target,samples,upstream=raw,
                         shape_reader=(lambda _:shape) if shape is not None else None,
                         reverse_budget=max(21000,samples+1000))
        from .topology_audit import step_audit,stl_audit
        topo=step_audit(output,shape=shape);audit=stl_audit(source)['exact_coordinate_weld']
        quality['topology_audit']={'step':topo}
        quality['acceptance'].update(
            exact_curve_on_surface_valid=topo['exact_curve_on_surface_valid'],
            manifold_step_topology=topo['free_boundary_edges']==0 and topo['nonmanifold_or_invalid_edge_uses']==0,
            manifold_source_topology=all(audit[k]==0 for k in ('boundary_edges','nonmanifold_edges','nonmanifold_vertex_links')),
            source_immutable=digest(source)==before)
        if raw.get('fit_mesh'):quality['fit_mesh']=raw['fit_mesh']
    checks=quality['acceptance'];required=list(dict.fromkeys(REQUIRED_CHECKS+['exact_curve_on_surface_valid']))
    checks['source_intersection_preflight_passed']=True;required.append('source_intersection_preflight_passed')
    quality['source_intersection_preflight']=preflight
    original_result=None
    if original_reference is not None:
        original=Path(original_reference);original_before=digest(original)
        if original.resolve()==source.resolve():
            original_result={'fidelity':copy.deepcopy(quality['fidelity']),
                             'acceptance':{'sampled_fidelity_within_target':checks.get('sampled_fidelity_within_target')}}
        else:
            emit('validate','Measuring the planar CAD fallback against the original uploaded geometry')
            original_result=validate(original,output,target,samples,
                shape_reader=(lambda _:shape) if shape is not None else None,
                reverse_budget=max(50000,samples+2000))
        checks['original_upload_fit_within_target']=original_result['acceptance']['sampled_fidelity_within_target'] is True
        checks['original_upload_immutable']=digest(original)==original_before
        required.extend(('original_upload_fit_within_target','original_upload_immutable'))
        quality['original_upload_fidelity']=original_result['fidelity']
        quality['original_upload_validation']={'source_sha256':original_before,'step_sha256':quality.get('step_sha256'),
            'target_tolerance_mm':target,'samples':samples,'source_immutable':checks['original_upload_immutable'],
            'passed':checks['original_upload_fit_within_target']}
    checks['source_immutable']=digest(source)==before and checks.get('source_immutable') is True
    quality['criteria_policy']='faceted_source_fidelity';quality['required_acceptance_checks']=required
    checks['accepted']=all(checks.get(key) is True for key in required)
    reduced=quality.get('fit_mesh') is not None
    quality.setdefault('representation',{}).update(
        classification='simplified_faceted_solid' if reduced else 'faithful_faceted_solid',
        policy='faceted',smooth_surfaces_recovered=False,not_an_all_analytic_reconstruction=True,
        source_triangle_geometry_preserved=not reduced,
        description=('Planar CAD faces follow the reduced mesh and are measured against the entire source mesh.'
                     if reduced else 'Source geometry represented as planar CAD faces; no smooth surfaces or design history recovered.'))
    if reduced:
        quality['representation']['preserved_source_patch_union_area_pct']=0.
    quality['construction_report']=str(output.with_suffix('.construction.json'))
    quality['download']=classify(quality) if checks['accepted'] else {
        'allowed':False,'above_tolerance':False,'reason':'Automatic planar CAD did not pass every full-source and upload check.'}
    _write(output.with_suffix('.evaluation.json'),quality)
    if runtime is not None:
        runtime.pop('validated_shape',None)
        if checks['accepted']:
            if shape is None:
                from .occ_tools import read_step
                shape=read_step(output)
            runtime['validated_shape']=shape
            if original_result is not None:
                runtime['automatic_original_validation']={'quality':original_result,
                    'reference_sha256':quality['original_upload_validation']['source_sha256'],
                    'step_sha256':quality.get('step_sha256'),'target_tolerance_mm':target,'samples':samples}
    return quality


def install(original):
    """Wrap an existing release converter without replacing its smooth methods."""
    if getattr(original,'_meshmelt_automatic_fallback',False):return original
    @wraps(original)
    def convert_mesh(mesh_path,step_path,tolerance=.01,policy='mesh',samples=20000,overwrite=False,
                     progress=None,intent=None,runtime=None,strategy='auto',strategy_options=None,
                     allow_fallback=True,*,original_profiles=None):
        args=(mesh_path,step_path,tolerance,policy,samples,overwrite,progress,intent,runtime,strategy,strategy_options)
        eligible=allow_fallback and policy=='analytic' and intent is None and strategy == 'auto'
        if not eligible:
            return original(*args,allow_fallback=allow_fallback,original_profiles=original_profiles)
        import numpy as np
        from .reconstruction import validate_strategy
        from .thread_intent import validate_intent
        from .validation import digest
        from .fit_mesh import fitting_mesh_cache
        from .cad_export import classify
        # Invalid configuration and fatal filesystem errors are not construction failures.
        _,options=validate_strategy(strategy,strategy_options,policy,intent);validate_intent(intent,policy)
        if not np.isfinite(tolerance) or tolerance<=0:raise ValueError('tolerance must be finite and positive')
        source=Path(mesh_path).resolve();output=Path(step_path).resolve()
        if source==output:raise ValueError('source mesh cannot be overwritten')
        if output.exists() and not overwrite:raise FileExistsError('output exists; choose a new path or --overwrite')
        before=digest(source)
        original_before=digest(original_profiles) if original_profiles is not None else None
        output.parent.mkdir(parents=True,exist_ok=True);started=time.perf_counter()
        with fitting_mesh_cache(output):
            if runtime is not None:
                runtime.pop('validated_shape',None);runtime.pop('automatic_original_validation',None)
            primary_completed=False
            try:
                quality=original(*args,allow_fallback=True,original_profiles=original_profiles)
            except (ValueError,RuntimeError) as exc:
                quality={'source':str(source),'source_sha256':before,'acceptance':{'accepted':False},
                         'criteria_policy':'source_fidelity','representation':{'classification':'reconstruction_failed'},
                         'reconstruction':{'status':'failed','message':str(exc)},
                         'error':{'type':type(exc).__name__,'message':str(exc)}}
                _write(output.with_suffix('.evaluation.json'),quality)
                primary_completed=True
            else:
                primary_completed=True
            finally:
                if not primary_completed and runtime is not None:
                    runtime.pop('validated_shape',None);runtime.pop('automatic_original_validation',None)
            if digest(source)!=before or (original_profiles is not None and digest(original_profiles)!=original_before):
                if runtime is not None:runtime.pop('validated_shape',None)
                raise RuntimeError('Source geometry changed during conversion')
            # Keep the converter's existing bounded/conforming fallback result;
            # do not repeat an already completed fallback sequence.
            if quality.get('automatic_fallback',{}).get('attempted'):
                return quality
            checks=quality.get('acceptance',{})
            diagnostic_retry=(checks.get('accepted') is False and checks.get('exact_curve_on_surface_valid') is False)
            if checks.get('accepted') is True or (classify(quality).get('allowed') and not diagnostic_retry):
                return quality
            target=float(quality.get('target_tolerance_mm',options.max_deviation_mm if strategy=='auto' else tolerance))
            if not np.isfinite(target) or target<=0:raise ValueError('Invalid fallback fit target')
            smooth=output.with_name('smooth-'+output.name)
            for suffix in ('.step','.construction.json','.evaluation.json'):
                path=output.with_suffix(suffix)
                if path.is_file():shutil.copyfile(path,smooth.with_suffix(suffix))
            archived=copy.deepcopy(quality);archived.update(step=str(smooth),construction_report=str(smooth.with_suffix('.construction.json')))
            _write(smooth.with_suffix('.evaluation.json'),archived)
            fallback={'attempted':True,'used':False,'reason':'smooth_candidate_rejected',
                      'smooth_acceptance':copy.deepcopy(quality.get('acceptance',{})),
                      'smooth_evaluation':str(smooth.with_suffix('.evaluation.json')),
                      'smooth_step':str(smooth) if smooth.is_file() else None}
            if runtime is not None:
                runtime.pop('validated_shape',None);runtime.pop('automatic_original_validation',None)
            planar=output.with_name('faceted-'+output.name);private_runtime={}
            try:
                candidate=recover_automatic_faceted(source,planar,target,samples,progress,private_runtime,original_profiles)
                fallback['faceted_acceptance']=copy.deepcopy(candidate['acceptance'])
                fallback['faceted_evaluation']=str(planar.with_suffix('.evaluation.json'))
                if candidate['acceptance'].get('accepted') is True:
                    for suffix in ('.step','.construction.json','.evaluation.json'):
                        planar.with_suffix(suffix).replace(output.with_suffix(suffix))
                    quality=candidate;quality.update(step=str(output),construction_report=str(output.with_suffix('.construction.json')))
                    raw=json.loads(output.with_suffix('.construction.json').read_text());raw['output']=str(output)
                    _write(output.with_suffix('.construction.json'),raw)
                    fallback.update(used=True,method='faceted',faceted_evaluation=str(output.with_suffix('.evaluation.json')))
                    if runtime is not None:runtime.update(private_runtime)
                else:
                    fallback['unavailable_reason']='Planar CAD did not pass every full-source and original-upload check.'
            except (ValueError,RuntimeError) as exc:
                fallback['unavailable_reason']=str(exc)
                _write(planar.with_suffix('.evaluation.json'),{'acceptance':{'accepted':False},'status':'declined','reason':str(exc)})
            if digest(source)!=before or (original_profiles is not None and digest(original_profiles)!=original_before):
                if runtime is not None:runtime.pop('validated_shape',None)
                raise RuntimeError('Source geometry changed during automatic fallback')
            if not fallback['used']:
                rejected=output.with_name('faceted-rejected-'+output.name)
                for suffix in ('.step','.construction.json','.evaluation.json'):
                    path=planar.with_suffix(suffix)
                    if path.is_file():path.replace(rejected.with_suffix(suffix))
                if rejected.with_suffix('.evaluation.json').is_file():
                    fallback['faceted_evaluation']=str(rejected.with_suffix('.evaluation.json'))
                if not quality.get('fidelity') and output.is_file():
                    unvalidated=output.with_name('unvalidated-'+output.name)
                    output.replace(unvalidated)
                    fallback['unvalidated_smooth_step']=str(unvalidated)
                if runtime is not None:
                    runtime.pop('validated_shape',None);runtime.pop('automatic_original_validation',None)
            quality['automatic_fallback']=fallback;quality['download']=classify(quality)
            quality['total_seconds']=time.perf_counter()-started
            _write(output.with_suffix('.evaluation.json'),quality)
            return quality
    convert_mesh._meshmelt_automatic_fallback=True
    return convert_mesh


def install_desktop_default(original):
    """Enable default Smooth fallback at the desktop entry, preserving core opt-out.

    Historical desktop workers explicitly disabled fallback for analytic/auto.
    Only that default UI combination overrides the old entry-point flag; direct
    converter callers and explicit intent/strategies retain their own policy.
    """
    if getattr(original,'_meshmelt_desktop_auto_fallback',False):return original
    from inspect import signature
    parameters=signature(original)
    @wraps(original)
    def desktop_convert(*args,**kwargs):
        bound=parameters.bind(*args,**kwargs)
        bound.apply_defaults()
        values=bound.arguments
        if values.get('policy')=='analytic' and values.get('strategy')=='auto' and values.get('intent') is None:
            values['allow_fallback']=True
            return original(*bound.args,**bound.kwargs)
        return original(*args,**kwargs)
    desktop_convert._meshmelt_desktop_auto_fallback=True
    return desktop_convert
