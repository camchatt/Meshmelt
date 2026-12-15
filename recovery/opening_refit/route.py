"""Qualify a constructive candidate before the generic smooth fallback.
Explicit strategy selection, intent, Strict Mesh and specialist routes bypass this hook.
"""
from pathlib import Path
import json
import os
import tempfile
import time
import numpy as np
from recovery.validation import digest
from recovery.topology_audit import stl_audit
from recovery.occ_tools import read_step


def try_construction(mesh_path,step_path,mesh,tolerance,samples,emit,runtime,before):
    if os.environ.get('MESHMELT_DISABLE_CONSTRUCTION')=='1' or len(mesh.faces)>60000:
        return None
    if step_path.exists() or step_path.with_suffix('.construction.json').exists():
        return None
    if mesh.euler_number not in range(-14,3,2) or not mesh.is_volume:
        return None
    # At least three orthogonal directions need real planar support.
    order=np.argsort(mesh.area_faces)[::-1][:64]
    normals=mesh.face_normals[order]
    dots=np.abs(normals@normals.T)
    if not np.any(np.diag(np.linalg.matrix_power((dots<.001).astype(int),3))):
        return None
    from .construction import convert
    started=time.perf_counter()
    emit('fit','Testing stock, cut and fillet order against the source mesh')
    with tempfile.TemporaryDirectory(dir=step_path.parent) as temp:
        path=Path(temp)/step_path.name
        try:
            report=convert(mesh_path,path,tolerance,samples=samples)
            q=report['readback']
            step=report['topology']
            source=stl_audit(mesh_path)
            weld=source['exact_coordinate_weld']
            peak=max(q['fidelity'][k]['max_mm'] for k in ('mesh_to_step_proxy','step_surface_to_mesh'))
            # The focused automatic pass needs stronger evidence than the requested error alone.
            if peak>min(.02,tolerance) or q['step_quality']['volume_relative_error']>.002:
                return None
            flags=q['acceptance']
            flags['manifold_source_topology']=all(weld[k]==0 for k in ('boundary_edges','nonmanifold_edges','nonmanifold_vertex_links'))
            flags['manifold_step_topology']=step['free_boundary_edges']==step['nonmanifold_or_invalid_edge_uses']==0
            flags['exact_curve_on_surface_valid']=step['exact_curve_on_surface_valid']
            flags['source_immutable']=digest(mesh_path)==before
            required=[k for k in flags if k not in ('accepted','exact_curve_on_surface_valid')]
            flags['accepted']=all(flags[k] for k in required)
            if not flags['accepted']:
                return None
            validated=read_step(path)
        except (ValueError,RuntimeError,TypeError,IndexError,ArithmeticError,np.linalg.LinAlgError) as error:
            emit('fit','Keeping the existing fitters. '+str(error)[:140])
            return None
        raw=step_path.with_suffix('.construction.json')
        q.update(strategy='construction_replay',source=str(mesh_path),step=str(step_path),
                 topology_audit={'mesh':source,'step':step},required_acceptance_checks=required,
                 construction_report=str(raw),total_seconds=time.perf_counter()-started)
        q['representation'].update(policy='analytic',tolerance_demoted_region_count=0,
                    builder_fallback_region_count=0,builder_fallback_source_area_pct=0.,
                    tolerance_demoted_area_pct=0.,preserved_source_patch_union_triangles=0,
                    preserved_source_patch_union_area_pct=0.,not_an_all_analytic_reconstruction=False)
        report.update(triangles=len(mesh.faces),policy='analytic',faces_fallback=0,unresolved_faces=0,
                      surfaces=q['step_quality']['surface_type_counts'])
        result=json.dumps(report,indent=2)
        if digest(mesh_path)!=before:
            raise RuntimeError('Input changed during construction search')
        with raw.open('x') as f:
            f.write(result)
        with step_path.open('xb') as f:
            f.write(path.read_bytes())
        step_path.with_suffix('.evaluation.json').write_text(json.dumps(q,indent=2))
        if runtime is not None:
            runtime['validated_shape']=validated
        emit('validate','Reopened the STEP and checked both directions against the mesh')
        return q
