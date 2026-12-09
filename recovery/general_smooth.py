"""General source-patch reconstruction; no fixture dimensions or shape lookup."""
from pathlib import Path
import json,shutil
import trimesh


def _projected_candidate(source,output,mesh,target,samples):
    from .projected_graph import build
    from .editability import checked_edit_export
    from .validation import validate,digest
    from .topology_audit import stl_audit,step_audit
    from .cad_export import classify
    before=digest(source)
    shape,construction=build(mesh,target);raw,serialization=checked_edit_export(shape,output)
    construction.update(serialization=serialization,faces_fallback=0,unresolved_faces=0,unresolved_area_pct=0.,builder_fallback_source_area_pct=0.,preserved_source_patch_union_area_pct=0.,retained_facet_source_union_area_pct=0.,analytic_source_area_pct=0.,bspline_source_area_pct=construction['top_source_area_pct']+construction['ruled_wall_source_area_pct'],general_freeform_enabled=True)
    q=validate(source,output,target,samples,upstream={'faces_fallback':0,'unresolved_faces':0},reverse_budget=max(samples+1000,10000));topo=step_audit(output,shape=raw);st=stl_audit(source)['exact_coordinate_weld'];c=q['acceptance'];c.update(source_immutable=digest(source)==before,exact_curve_on_surface_valid=topo['exact_curve_on_surface_valid'],manifold_step_topology=topo['free_boundary_edges']==0 and topo['nonmanifold_or_invalid_edge_uses']==0,manifold_source_topology=all(st[k]==0 for k in ('boundary_edges','nonmanifold_edges','nonmanifold_vertex_links')))
    q['required_acceptance_checks']=[k for k in c if k!='accepted'];c['accepted']=all(c[k] for k in q['required_acceptance_checks']);q['topology_audit']={'step':topo};q['download']=classify(q)
    output.with_suffix('.construction.json').write_text(json.dumps(construction,indent=2,default=str));output.with_suffix('.evaluation.json').write_text(json.dumps(q,indent=2,default=str));return q,construction,raw


def reconstruct(source,output,options,progress=None,runtime=None,samples=20000):
    from .convert import _convert_primary
    from .cad_export import classify
    source=Path(source);output=Path(output);mesh=trimesh.load(source,force='mesh',process=True);emit=progress or (lambda *a:None)
    if len(mesh.faces)>30000:raise ValueError('General smooth recovery is currently bounded to 30,000 input triangles; reduce a copy or choose another method')
    q=_convert_primary(source,output,options.max_deviation_mm,'analytic',samples,True,progress,None,runtime,'generic',None,_general_smooth=True)
    raw=json.loads(output.with_suffix('.construction.json').read_text());mixed=bool(raw['faces_fallback'] or raw['unresolved_faces']);attempt=None
    if mixed or not classify(q)['allowed']:
        candidate=output.with_name('projected-'+output.name)
        emit('projected_graph','Checking source-derived graph parameterization and exact cap/base closure')
        try:
            projected,construction,shape=_projected_candidate(source,candidate,mesh,options.max_deviation_mm,samples)
            attempt={'status':'validated' if classify(projected)['allowed'] else 'blocked','acceptance':projected['acceptance'],'construction':construction,'evaluation':str(candidate.with_suffix('.evaluation.json'))}
            if classify(projected)['allowed']:
                initial=output.with_name('patch-first-'+output.name)
                for suffix in ['.step','.construction.json','.evaluation.json']:shutil.copyfile(output.with_suffix(suffix),initial.with_suffix(suffix));shutil.copyfile(candidate.with_suffix(suffix),output.with_suffix(suffix))
                q=projected;raw=construction;mixed=False;q['step']=str(output);q['step_sha256']=projected['step_sha256'];q['initial_patch_attempt']=str(initial.with_suffix('.evaluation.json'))
                if runtime is not None:runtime['validated_shape']=shape
        except (ValueError,RuntimeError) as exc:attempt={'status':'declined','reason':str(exc)}
    counts=q['step_quality']['surface_type_counts'];download=classify(q);q.update(strategy='general_smooth',criteria_policy='general_smooth',strategy_options=options.model_dump(),construction_report=str(output.with_suffix('.construction.json')))
    q['reconstruction']={'status':'ready' if q['acceptance']['accepted'] else 'above_tolerance' if download['allowed'] else 'rejected','strategy':'general_smooth','message':'General source-derived analytic and bicubic B-spline patch reconstruction'+('; some source planar patches remain.' if mixed else '.'),'max_deviation_mm':options.max_deviation_mm,'smooth_faces':sum(n for k,n in counts.items() if k!='plane'),'freeform_source_area_pct':raw.get('bspline_source_area_pct'),'analytic_source_area_pct':raw.get('analytic_source_area_pct'),'unresolved_source_area_pct':raw.get('unresolved_area_pct',0.),'builder_fallback_source_area_pct':raw.get('builder_fallback_source_area_pct',0.),'retained_facet_source_union_area_pct':raw.get('retained_facet_source_union_area_pct',0.),'projected_graph':attempt}
    q['representation'].update(classification='general_smooth_with_retained_source_patches' if mixed else 'general_smooth_analytic_and_bspline',general_patch_fitter=True,fully_smooth_source_coverage=not mixed)
    q['limitations']=['General patch fitting is not arbitrary mesh recovery or original CAD history restoration.','LSCM charts require usable disk-like parameterizations; shared trims and raw exact solid checks can fail.','Projected graph adaptation requires one supporting planar base, a simple footprint and a single-valued top; it rejects overhangs/holes.','No global G1 continuity claim is made across independent fitted patches; projected cap is one bicubic support with intentional cap/wall creases.','Source deviations and boundary movement are measured approximations, not certified global bounds.','General smooth path currently limits input to 30,000 triangles.']
    q['download']=classify(q);output.with_suffix('.evaluation.json').write_text(json.dumps(q,indent=2,default=str));return q
