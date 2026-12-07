"""Local mesh to validated mixed analytic STEP using the vendored MIT reconstructor.

python -m recovery.convert INPUT.stl OUTPUT.step --tolerance .01
"""
from __future__ import annotations
import argparse,json,sys,time,copy
from collections import Counter
from pathlib import Path
import numpy as np




def region_samples(mesh,triangles):
    t=np.asarray(mesh.triangles)[triangles]
    return np.concatenate([t.reshape(-1,3),((t+np.roll(t,1,axis=1))/2).reshape(-1,3),t.mean(1)])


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


def convert_mesh(mesh_path,step_path,tolerance=.01,policy='mesh',samples=20000,overwrite=False,progress=None,intent=None,runtime=None,strategy='auto',strategy_options=None):
    from mesh2cad.segment import Segmenter,load_mesh,flag_unresolved
    from mesh2cad.brep import Builder,write_step
    from mesh2cad.__main__ import verify_step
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
    before=digest(mesh_path);step_path.parent.mkdir(parents=True,exist_ok=True);start=time.perf_counter()
    emit=progress or (lambda stage,message:None)
    emit('inspect','Reading source mesh')
    mesh=load_mesh(str(mesh_path));emit('fit','Finding planar and analytic surface regions')
    selected,evidence=select_strategy(mesh,strategy)
    if selected!='generic':
        return reconstruct(mesh_path,step_path,selected,options,evidence,emit,runtime,samples)
    emit('segment_init',f'Indexing {len(mesh.faces)} triangles and building planar patches')
    seg=Segmenter(mesh,verbose=True);seg.progress=emit
    regions=seg.run();flag_unresolved(seg,regions)
    original_counts=dict(Counter(r.kind for r in regions));demotions=[]
    if policy=='mesh':regions,demotions=retain_mesh_tolerance(seg,regions,tolerance)
    flag_unresolved(seg,regions)
    emit('build','Constructing shared edges and sewing a BRep candidate')
    builder=Builder(mesh,regions,seg.tol,verbose=True);builder.progress=emit;shape=builder.build()
    emit('write_step','Writing candidate STEP')
    if not write_step(shape,str(step_path)):raise RuntimeError('STEP writer failed')
    check=verify_step(str(step_path))
    deliberate_ids=set(t for d in demotions for t in d['source_triangle_ids'])
    builder_ids=set(int(t) for fallback in builder.report['fallback_regions'] for t in regions[fallback['region']].tris)
    preserved_ids=deliberate_ids|builder_ids
    preserved_area=float(mesh.area_faces[list(preserved_ids)].sum()) if preserved_ids else 0.
    raw={'input':str(mesh_path),'output':str(step_path),'triangles':len(mesh.faces),'regions':len(regions),
         'original_surface_regions':original_counts,'surfaces':dict(Counter(r.kind for r in regions)),
         'tolerance':seg.tol,'requested_mesh_tolerance_mm':tolerance,'policy':policy,
         'unresolved_faces':sum(r.unresolved for r in regions),
         'unresolved_area_pct':100*float(sum(mesh.area_faces[r.tris].sum() for r in regions if r.unresolved))/mesh.area,
         'tolerance_demotions':demotions,'builder_fallback_source_area_pct':100*float(mesh.area_faces[list(builder_ids)].sum())/mesh.area if builder_ids else 0.,
         'preserved_source_patch_union_triangles':len(preserved_ids),'preserved_source_patch_union_area_pct':100*preserved_area/mesh.area,'tolerance_demoted_area_pct':100*sum(d['source_area_mm2'] for d in demotions)/mesh.area,
         'construction_seconds':time.perf_counter()-start,**builder.report,**check}
    raw_path=step_path.with_suffix('.construction.json')
    raw_path.write_text(json.dumps(raw,indent=2,default=lambda v:v.tolist() if hasattr(v,'tolist') else str(v)))
    emit('validate','Reimporting STEP and measuring bidirectional surface fidelity')
    roundtrip=[]
    quality=validate(mesh_path,step_path,tolerance,samples,upstream=raw,shape_observer=roundtrip.append)
    if runtime is not None:runtime['validated_shape']=roundtrip[0]
    emit('topology','Checking manifold edges, vertex links and source integrity')
    quality['topology_audit']={'mesh':stl_audit(mesh_path),'step':step_audit(step_path,shape=roundtrip[0])}
    topo=quality['topology_audit']['step'];source_topo=quality['topology_audit']['mesh']['exact_coordinate_weld']
    quality['acceptance']['manifold_step_topology']=topo['free_boundary_edges']==0 and topo['nonmanifold_or_invalid_edge_uses']==0
    quality['acceptance']['manifold_source_topology']=source_topo['boundary_edges']==0 and source_topo['nonmanifold_edges']==0 and source_topo['nonmanifold_vertex_links']==0
    quality['acceptance'].pop('zero_builder_fallback',None)
    quality['representation'].update({'policy':policy,'tolerance_demoted_region_count':len(demotions),
                                     'tolerance_demoted_area_pct':raw['tolerance_demoted_area_pct'],'builder_fallback_region_count':raw['faces_fallback'],
                                     'builder_fallback_source_area_pct':raw['builder_fallback_source_area_pct'],'preserved_source_patch_union_triangles':len(preserved_ids),
                                     'preserved_source_patch_union_area_pct':raw['preserved_source_patch_union_area_pct'],
                                     'classification':'mixed_analytic_and_explicit_planar_mesh_patches' if demotions or raw['faces_fallback'] else 'analytic_with_unresolved_planar_regions',
                                     'not_an_all_analytic_reconstruction':bool(demotions or raw['faces_fallback'] or raw['unresolved_faces'])})
    quality['acceptance']['source_immutable']=digest(mesh_path)==before
    required=[k for k in quality['acceptance'] if k!='accepted']
    quality['required_acceptance_checks']=required
    quality['acceptance']['accepted']=all(quality['acceptance'][k] for k in required)
    quality['construction_report']=str(raw_path);quality['total_seconds']=time.perf_counter()-start
    report_path=step_path.with_suffix('.evaluation.json');report_path.write_text(json.dumps(quality,indent=2,default=str))
    print(json.dumps({'step':str(step_path),'evaluation':str(report_path),'acceptance':quality['acceptance'],
                      'step_surface_counts':quality['step_quality']['surface_type_counts'],
                      'mesh_to_step_max_mm':quality['fidelity']['mesh_to_step_proxy']['max_mm'],
                      'step_to_mesh_max_mm':quality['fidelity']['step_surface_to_mesh']['max_mm'],
                      'tolerance_demoted_area_pct':raw['tolerance_demoted_area_pct']},indent=2),flush=True)
    return quality


def main():
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('mesh',type=Path);parser.add_argument('output',type=Path)
    parser.add_argument('--tolerance',type=float,default=.01);parser.add_argument('--policy',choices=['mesh','analytic'],default='mesh')
    parser.add_argument('--samples',type=int,default=20000);parser.add_argument('--overwrite',action='store_true')
    args=parser.parse_args();quality=convert_mesh(args.mesh,args.output,args.tolerance,args.policy,args.samples,args.overwrite)
    return 0 if quality['acceptance']['accepted'] else 2

if __name__=='__main__':raise SystemExit(main())
