"""General source-patch reconstruction; no fixture dimensions or shape lookup."""

from pathlib import Path

import json,shutil

import trimesh

from .errors import AdmittedFairReconstructionError





def _projected_candidate(source,output,mesh,target,samples):

    from .projected_graph import build

    from .editability import checked_edit_export

    from .validation import validate,digest

    from .topology_audit import stl_audit,step_audit

    from .cad_export import classify

    before=digest(source)

    shape,construction=build(mesh,target);raw,serialization=checked_edit_export(shape,output,require_exact=False)

    construction.update(serialization=serialization,faces_fallback=0,unresolved_faces=0,unresolved_area_pct=0.,builder_fallback_source_area_pct=0.,preserved_source_patch_union_area_pct=0.,retained_facet_source_union_area_pct=0.,analytic_source_area_pct=0.,bspline_source_area_pct=construction['top_source_area_pct']+construction['ruled_wall_source_area_pct'],general_freeform_enabled=True)

    q=validate(source,output,target,samples,upstream={'faces_fallback':0,'unresolved_faces':0},reverse_budget=max(samples+1000,10000));topo=step_audit(output,shape=raw);st=stl_audit(source)['exact_coordinate_weld'];c=q['acceptance'];c.update(source_immutable=digest(source)==before,exact_curve_on_surface_valid=topo['exact_curve_on_surface_valid'],manifold_step_topology=topo['free_boundary_edges']==0 and topo['nonmanifold_or_invalid_edge_uses']==0,manifold_source_topology=all(st[k]==0 for k in ('boundary_edges','nonmanifold_edges','nonmanifold_vertex_links')))

    q['required_acceptance_checks']=[k for k in c if k not in ('accepted','exact_curve_on_surface_valid')];c['accepted']=all(c[k] for k in q['required_acceptance_checks']);q['topology_audit']={'step':topo};q['download']=classify(q)

    output.with_suffix('.construction.json').write_text(json.dumps(construction,indent=2,default=str));output.with_suffix('.evaluation.json').write_text(json.dumps(q,indent=2,default=str));return q,construction,raw





def _layered_candidate(source,output,mesh,target,samples,progress):

    from .fair_layered import build

    from .editability import checked_edit_export

    from .validation import validate,digest

    from .topology_audit import stl_audit,step_audit

    from .cad_export import classify

    before=digest(source)

    shape,construction=build(mesh,target,progress)

    progress('layered_export','Exporting and checking fresh raw STEP curve consistency')

    raw,serialization=checked_edit_export(shape,output,require_exact=False)

    construction['serialization']=serialization

    progress('layered_validation','Measuring complete original mesh against the reconstructed CAD')

    q=validate(source,output,target,samples,proxy_deflection=min(.005,target*.05),upstream={'faces_fallback':0,'unresolved_faces':0},reverse_budget=max(samples+1000,10000))

    topo=step_audit(output,shape=raw);st=stl_audit(source)['exact_coordinate_weld'];c=q['acceptance']

    c.update(source_immutable=digest(source)==before,exact_curve_on_surface_valid=topo['exact_curve_on_surface_valid'],manifold_step_topology=topo['free_boundary_edges']==0 and topo['nonmanifold_or_invalid_edge_uses']==0,manifold_source_topology=all(st[k]==0 for k in ('boundary_edges','nonmanifold_edges','nonmanifold_vertex_links')))

    q['surface_quality']=construction['surface_quality'];c.update(construction['surface_quality']['checks']);q['representation'].update(classification='general_smooth_fair_regions')

    q['required_acceptance_checks']=[k for k in c if k not in ('accepted','exact_curve_on_surface_valid')];c['accepted']=all(c[k] for k in q['required_acceptance_checks']);q['topology_audit']={'step':topo};q['download']=classify(q)

    output.with_suffix('.construction.json').write_text(json.dumps(construction,indent=2,default=str))

    return q,construction,raw





def reconstruct(source,output,options,progress=None,runtime=None,samples=20000,*,construction_search=False,section_search=False,original_profiles=None):

    from .convert import _convert_primary

    from .cad_export import classify

    source=Path(source);output=Path(output);mesh=trimesh.load(source,force='mesh',process=True);emit=progress or (lambda *a:None)

    # Region-first admission precedes triangle-patch enumeration. Dense organic

    # section families must not enter the analytic patch grower's quadratic work.

    layered_attempt=None;layered_admitted=False

    def layered_emit(stage,message):

        nonlocal layered_admitted

        if stage=='fair_source_regions':layered_admitted=True

        emit(stage,message)

    import numpy as np

    ext=np.sort(np.ptp(mesh.vertices,axis=0))

    if ext[2]>=4*ext[1] and ext[1]>=2*ext[0]:

        try:

            q,construction,shape=_layered_candidate(source,output,mesh,options.max_deviation_mm,samples,layered_emit)

            if classify(q)['allowed']:

                q.update(strategy='general_smooth',criteria_policy='general_smooth',strategy_options=options.model_dump(),construction_report=str(output.with_suffix('.construction.json')))

                q['reconstruction']={'status':'ready' if q['acceptance']['accepted'] else 'above_tolerance','strategy':'general_smooth','message':'Fair source-derived surfaces with measured rim, end, opening and local feature checks.','max_deviation_mm':options.max_deviation_mm,'smooth_faces':sum(n for k,n in q['step_quality']['surface_type_counts'].items() if k!='plane'),'layered_sections':construction,'projected_graph':None,'unresolved_source_area_pct':0.,'builder_fallback_source_area_pct':0.,'retained_facet_source_union_area_pct':0.}

                q['representation'].update(classification='general_smooth_fair_regions',general_patch_fitter=True,fully_smooth_source_coverage=True)

                q['limitations']=construction['limitations']+['Measured deviations are sampled approximations, not certified global bounds.']

                q['download']=classify(q)

                if runtime is not None:runtime['validated_shape']=shape

                output.with_suffix('.evaluation.json').write_text(json.dumps(q,indent=2,default=str))

                return q

            if layered_admitted:raise AdmittedFairReconstructionError('Required fair-region integrity checks did not pass: '+str(q['acceptance']))

            layered_attempt={'status':'rejected','acceptance':q['acceptance']}

        except (ValueError,RuntimeError) as exc:

            if layered_admitted:raise AdmittedFairReconstructionError('Admitted layered Smooth reconstruction failed required geometry checks: '+str(exc)) from exc

            layered_attempt={'status':'declined','reason':str(exc)}

    # Preserve admitted fair-region reconstruction before bounded history search.

    # Explicit strategies and recursive generic fitting never opt into this hook.

    if construction_search and original_profiles is not None:
        from .countersunk_stock import try_countersunk_stock

        proposal = try_countersunk_stock(mesh, source, output, options, emit, runtime, samples, original_profiles)
        if proposal is not None:
            return proposal

    if construction_search:

        from .opening_refit.route import try_construction

        from .validation import digest

        proposal=try_construction(source,output,mesh,options.max_deviation_mm,samples,

                                  emit,runtime,digest(source))

        if proposal is not None:

            return proposal

    # Preserve the existing ruler/fair-family route before other compact fitters.

    from .clean_auto import supported_stock, compact_stock
    stock_result=None
    if section_search and original_profiles is None and supported_stock(mesh):
        import tempfile
        with tempfile.TemporaryDirectory(dir=output.parent) as folder:
            trial=Path(folder)/output.name
            state={}
            try:
                emit('stock','Checking six supported stock planes before section lofts')
                result=_convert_primary(source,trial,options.max_deviation_mm,'analytic',samples,True,
                                        progress,None,state,'generic',None,_general_smooth=True,
                                        _validation_source=source)
                report=json.loads(trial.with_suffix('.construction.json').read_text())
                if compact_stock(result,report,len(mesh.faces)) and classify(result)['allowed']:
                    shutil.copyfile(trial,output)
                    report.update(output=str(output),stock_priority=True)
                    output.with_suffix('.construction.json').write_text(json.dumps(report,indent=2))
                    result.update(step=str(output),stock_priority=True)
                    if runtime is not None:runtime.update(state)
                    stock_result=result
            except (ValueError,RuntimeError) as exc:
                emit('stock_declined',str(exc))

    if section_search and stock_result is None:

        from .section_candidates import try_section_fit

        proposal=try_section_fit(mesh,source,output,options,emit,runtime,samples,

                                 original_profiles=original_profiles)

        if proposal is not None:

            return proposal

    if section_search and stock_result is None:
        from .rounded_stock import try_rounded_stock

        proposal = try_rounded_stock(mesh, source, output, options, emit, runtime, samples, original_profiles)
        if proposal is not None:
            return proposal

    from .fit_mesh import fitting_mesh
    output.parent.mkdir(parents=True,exist_ok=True)
    q=None;patch_error=None;fit_report=None
    try:
        if stock_result is not None:
            q=stock_result
        else:
            with fitting_mesh(source,mesh,output,MAX_GENERAL_SMOOTH_TRIANGLES,emit) as (fit_source,fit_report):
                q=_convert_primary(fit_source,output,options.max_deviation_mm,'analytic',samples,True,progress,None,runtime,'generic',None,
                               _general_smooth=True,_validation_source=source)
    except (ValueError,RuntimeError) as error:
        if len(mesh.faces)<=MAX_GENERAL_SMOOTH_TRIANGLES:
            raise
        patch_error=error
    raw=json.loads(output.with_suffix('.construction.json').read_text()) if q is not None else {}
    mixed=bool(raw.get('faces_fallback') or raw.get('unresolved_faces'));attempt=None
    if q is None or mixed or not classify(q)['allowed']:
        candidate=output.with_name('projected-'+output.name)
        emit('projected_graph','Checking source-derived graph parameterization and exact cap/base closure')
        try:
            projected,construction,shape=_projected_candidate(source,candidate,mesh,options.max_deviation_mm,samples)
            attempt={'status':'validated' if classify(projected)['allowed'] else 'blocked','acceptance':projected['acceptance'],'construction':construction,'evaluation':str(candidate.with_suffix('.evaluation.json'))}
            if classify(projected)['allowed'] and (q is None or projected['acceptance']['accepted'] or not q['acceptance']['accepted']):
                initial=output.with_name('patch-first-'+output.name)
                for suffix in ['.step','.construction.json','.evaluation.json']:
                    if q is not None:shutil.copyfile(output.with_suffix(suffix),initial.with_suffix(suffix))
                    shutil.copyfile(candidate.with_suffix(suffix),output.with_suffix(suffix))
                if q is not None:projected['initial_patch_attempt']=str(initial.with_suffix('.evaluation.json'))
                q=projected;raw=construction;mixed=False;fit_report=None;q['step']=str(output)
                if runtime is not None:runtime['validated_shape']=shape
        except (ValueError,RuntimeError) as exc:attempt={'status':'declined','reason':str(exc)}
    if q is None:
        if output.is_file():
            output.replace(output.with_name('unvalidated-'+output.name))
        raise ValueError(f'General smooth could not build a candidate. {patch_error}') from patch_error
    if fit_report is not None:
        q['fit_mesh']=fit_report
        raw.update(input=str(source),fit_mesh=fit_report)
        output.with_suffix('.construction.json').write_text(json.dumps(raw,indent=2,default=str))
    counts=q['step_quality']['surface_type_counts'];download=classify(q);q.update(strategy='general_smooth',criteria_policy='general_smooth',strategy_options=options.model_dump(),construction_report=str(output.with_suffix('.construction.json')))

    q['reconstruction']={'status':'ready' if q['acceptance']['accepted'] else 'above_tolerance' if download['allowed'] else 'rejected','strategy':'general_smooth','message':'General source-derived analytic and bicubic B-spline patch reconstruction'+('; some source planar patches remain.' if mixed else '.'),'max_deviation_mm':options.max_deviation_mm,'smooth_faces':sum(n for k,n in counts.items() if k!='plane'),'freeform_source_area_pct':raw.get('bspline_source_area_pct'),'analytic_source_area_pct':raw.get('analytic_source_area_pct'),'unresolved_source_area_pct':raw.get('unresolved_area_pct',0.),'builder_fallback_source_area_pct':raw.get('builder_fallback_source_area_pct',0.),'retained_facet_source_union_area_pct':raw.get('retained_facet_source_union_area_pct',0.),'projected_graph':attempt,'layered_sections':layered_attempt}

    q['representation'].update(classification='general_smooth_with_retained_source_patches' if mixed else 'general_smooth_analytic_and_bspline',general_patch_fitter=True,fully_smooth_source_coverage=not mixed)

    if q['acceptance'].get('planar_reconstruction_supported'):
        q['criteria_policy']='planar_source_fidelity'
        q['representation'].update(classification='planar_mesh_reconstruction',fully_smooth_source_coverage=False)
        q['reconstruction']['message']='Recovered planar CAD faces with shared trim edges.'
        q['reconstruction']['planar_evidence']=raw.get('planar_evidence')

    q['limitations']=['General patch fitting is not arbitrary mesh recovery or original CAD history restoration.','LSCM charts require usable disk-like parameterizations; shared trims and raw exact solid checks can fail.','Projected graph adaptation requires one supporting planar base, a simple footprint and a single-valued top; it rejects overhangs/holes.','No global G1 continuity claim is made across independent fitted patches; projected cap is one bicubic support with intentional cap/wall creases.','Source deviations and boundary movement are measured approximations, not certified global bounds.','Generic fitting is bounded to 30,000 working triangles; admitted dense inputs use a validated fit mesh and retain full-resolution source deviation and topology checks. Construction coverage fractions describe the fit mesh when reduction is used.']

    q['download']=classify(q);output.with_suffix('.evaluation.json').write_text(json.dumps(q,indent=2,default=str));return q






MAX_GENERAL_SMOOTH_TRIANGLES = 30_000
