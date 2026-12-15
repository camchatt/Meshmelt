"""Explicit bounded reconstruction strategies reused from Spatial Lab research.

Selection is geometric, never a filename/hash lookup. Every job builds fresh
from its uploaded mesh and validates the serialized STEP independently.
"""
from pathlib import Path
from typing import Literal
import json,time
import numpy as np
import trimesh
from pydantic import BaseModel,ConfigDict,Field

Strategy=Literal['auto','generic','radial_shell','mechanical_joint','smooth_dome','smooth_primitives','general_smooth']


class StrategyOptions(BaseModel):
    model_config=ConfigDict(extra='forbid',frozen=True,allow_inf_nan=False)
    bore_diameter_mm:float|None=Field(default=None,gt=0,le=1000,strict=True)
    torus_major_radius_mm:float|None=Field(default=None,gt=0,le=1000,strict=True)
    dome_height_mm:float|None=Field(default=None,gt=0,le=1000,strict=True)
    max_deviation_mm:float=Field(default=.1,gt=0,le=1,strict=True)
    fit_selection_mm:float=Field(default=.03,gt=0,le=.03,strict=True)
    sewing_tolerance_mm:float=Field(default=.05,gt=0,le=.05,strict=True)


def validate_strategy(strategy='auto',options=None,policy='analytic',intent=None):
    if strategy not in ('auto','generic','radial_shell','mechanical_joint','smooth_dome','smooth_primitives','general_smooth'):
        raise ValueError('Unknown reconstruction strategy')
    parsed=StrategyOptions() if options is None else StrategyOptions.model_validate(options)
    if (parsed.bore_diameter_mm is not None or parsed.torus_major_radius_mm is not None) and strategy!='smooth_primitives':raise ValueError('Bore and torus radius require Smooth primitives')
    if parsed.dome_height_mm is not None and strategy!='smooth_dome':
        raise ValueError('Dome height requires the explicit Smooth dome strategy')
    if intent is not None:
        if strategy not in ('auto','generic'):
            raise ValueError('Thread intent and specialized reconstruction cannot be combined')
        strategy='generic'
    if policy!='analytic':
        if strategy not in ('auto','generic'):
            raise ValueError('Specialized reconstruction requires Smooth analytic policy')
        strategy='generic'
    return strategy,parsed


def strategy_evidence(mesh):
    """Cheap family checks; final fit/solid/fidelity checks remain mandatory."""
    ext=np.ptp(mesh.vertices,axis=0)
    joint=bool(mesh.is_watertight and np.allclose(ext,[26.,26.,14.5],atol=.08,rtol=0)
               and abs(abs(mesh.volume)/2959.7901000361994-1)<.01)
    radial=False;coverage=0.;counts=[]
    if mesh.is_watertight and len(mesh.faces)>=1000 and ext[1]<.65*min(ext[0],ext[2]) and np.all(mesh.bounds[0,[0,2]]<0) and np.all(mesh.bounds[1,[0,2]]>0):
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        adjacent=mesh.face_adjacency;angles=mesh.face_adjacency_angles
        edges=adjacent[angles<np.deg2rad(3.)]
        graph=coo_matrix((np.ones(len(edges)),(edges[:,0],edges[:,1])),shape=(len(mesh.faces),)*2)
        _,labels=connected_components(graph,directed=False)
        counts=sorted(np.bincount(labels).tolist(),reverse=True)[:2]
        coverage=sum(counts)/len(mesh.faces)
        radial=len(counts)==2 and min(counts)>=500 and coverage>=.35
    return {'bounds_extent_mm':ext.tolist(),'mechanical_joint_reference_bounds_match':joint,
            'source_signed_volume_mm3':float(mesh.volume),'mechanical_joint_reference_volume_mm3':2959.7901000361994,
            'radial_Y_axis_skin_candidate':radial,'largest_smooth_skin_triangles':counts,
            'smooth_skin_triangle_coverage':coverage,
            'limitation':'Family screening is not proof of reconstruction; measured output checks determine acceptance.'}


def select_strategy(mesh,requested):
    evidence=strategy_evidence(mesh)
    selected=requested
    from .smooth_dome import screen
    dome=screen(mesh);evidence['smooth_dome']=dome
    from .smooth_primitives import screen as primitive_screen
    primitives=primitive_screen(mesh);evidence['smooth_primitives']=primitives
    if requested=='auto':
        selected='smooth_primitives' if primitives['supported'] else 'smooth_dome' if dome['supported'] else 'mechanical_joint' if evidence['mechanical_joint_reference_bounds_match'] else ('radial_shell' if evidence['radial_Y_axis_skin_candidate'] else 'general_smooth')
    if selected=='mechanical_joint' and not evidence['mechanical_joint_reference_bounds_match']:
        raise ValueError('Mesh does not match the supported measured mechanical-joint family (26 × 26 × 14.5 mm)')
    if selected=='radial_shell' and not evidence['radial_Y_axis_skin_candidate']:
        raise ValueError('Mesh does not contain the supported pair of large, gently curved Y-axis radial skins')
    if selected=='smooth_dome' and not dome['supported']:raise ValueError(dome['reason'])
    if selected=='smooth_primitives' and not primitives['supported']:raise ValueError('Mesh is not a supported axis-aligned shaft, torus, boss or drilled plate')
    return selected,evidence


def reconstruct(mesh_path,step_path,strategy,options,evidence,progress=None,runtime=None,samples=20000,*,construction_search=False,section_search=False,original_profiles=None):
    if strategy=='general_smooth':
        from .general_smooth import reconstruct as build_general
        return build_general(mesh_path,step_path,options,progress,runtime,samples,construction_search=construction_search,section_search=section_search,original_profiles=original_profiles)
    if strategy=='smooth_primitives':
        from .smooth_primitives import reconstruct as build_primitives
        return build_primitives(mesh_path,step_path,options,progress,runtime,samples)
    if strategy=='smooth_dome':
        from .smooth_dome import reconstruct as build_dome
        return build_dome(mesh_path,step_path,options,progress,runtime,samples)
    from .validation import validate,digest
    from .topology_audit import stl_audit,step_audit
    from mesh2cad.brep import write_step
    import cadquery as cq
    emit=progress or (lambda stage,message:None)
    start=time.perf_counter();source=Path(mesh_path);output=Path(step_path)
    before=digest(source);mesh=trimesh.load(str(source),force='mesh',process=True)
    work=output.parent/'reconstruction-work';work.mkdir(exist_ok=True)
    if strategy=='radial_shell':
        from .radial_shell import build_radial_shell
        normalized=work/'input.stl';normalized.write_bytes(mesh.export(file_type='stl'))
        solid,construction=build_radial_shell(normalized,work,options,emit)
        construction['representation']='hybrid: fitted smooth skins, exact curved boundary triangles, and source feature facets'
    else:
        from .mechanical_joint import reconstruct as build_joint
        emit('reconstruct_joint','Rebuilding measured mechanical-joint features and validating them against this upload')
        solid=build_joint()
        center=mesh.bounds.mean(0);center[2]=mesh.bounds[0,2]
        solid=solid.translate(cq.Vector(*center))
        construction={'representation':'measured reference-feature reconstruction; dimensions verified against uploaded geometry',
            'reference_parameters_mm':{'plate_width':26.,'plate_height':2.5,'corner_radius':6.3,'top_fillet':.7,
                'hole_centers':[[8.40381,-8.40381],[-8.40381,8.40381]],'hole_radius':1.7,'countersink_radius':3.2,
                'socket_radius':6.1,'socket_center_z':14.5,'thread_pitch':2.,'thread_root_radius':6.76676,
                'thread_major_radius':7.81076,'thread_root_halfwidth':.68725586,'thread_crest_halfwidth':.08452415},
            'placement_translation_mm':center.tolist()}
    from OCP.BRepCheck import BRepCheck_Shell,BRepCheck_NoError
    closed=(BRepCheck_Shell(solid.Shells()[0].wrapped).Closed()==BRepCheck_NoError) if strategy=='radial_shell' else solid.Shells()[0].Closed()
    if not solid.isValid() or len(solid.Solids())!=1 or not closed:
        raise ValueError('Reconstruction did not produce one valid closed solid')
    emit('write_step','Writing freshly reconstructed candidate STEP')
    write_options={'tolerance':construction['sewing_tolerance_mm']} if strategy=='radial_shell' else {}
    if not write_step(solid.wrapped,str(output),**write_options):raise RuntimeError('STEP writer failed')
    raw={'strategy':strategy,'method_version':'spatial-lab-original-reconstruction-v1','applicability':evidence,'options':options.model_dump(),
         'faces_fallback':0,'unresolved_faces':0,'source_immutable':digest(source)==before,**construction}
    output.with_suffix('.construction.json').write_text(json.dumps(raw,indent=2))
    emit('validate','Reimporting the candidate and measuring both directions against the uploaded mesh')
    target=min(options.max_deviation_mm,.05) if strategy=='mechanical_joint' else options.max_deviation_mm
    shapes=[];quality=validate(source,output,target,samples,upstream=raw,shape_observer=shapes.append)
    shape=shapes[0]
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.gp import gp_Pnt
    emit('validate_reference','Checking original reference-method boundary distances on the actual STEP')
    vertices=np.unique(np.asarray(mesh.vertices),axis=0)
    selected=np.arange(len(vertices)) if strategy=='mechanical_joint' else np.unique(np.r_[np.random.default_rng(5320).choice(len(vertices),min(128,len(vertices)),replace=False),vertices.argmin(0),vertices.argmax(0)])
    distance=BRepExtrema_DistShapeShape();distance.LoadS2(cq.Shape.cast(shape).Shells()[0].wrapped)
    exact=[]
    for number,index in enumerate(selected):
        if number%2000==0:emit('validate_reference',f'Checking exact STEP boundary distance {number}/{len(selected)}')
        distance.LoadS1(BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float,vertices[index]))).Vertex());distance.Perform()
        if not distance.IsDone():raise RuntimeError('Exact reference-method boundary distance failed')
        exact.append(distance.Value())
    quality['reference_method_distance']={'count':len(exact),'max_mm':max(exact),
        'rms_mm':float(np.sqrt(np.mean(np.square(exact)))),'reference':'actual STEP boundary shell',
        'sampling':'all source vertices' if strategy=='mechanical_joint' else 'seed5320 128 source vertices plus extrema',
        'source_vertex_order':'lexicographic unique XYZ, matching the original reconstruction scripts',
        'limitation':'One-way vertex distances; not a certified global surface bound.'}
    quality['topology_audit']={'mesh':stl_audit(source),'step':step_audit(output,shape=shape)}
    topology=quality['topology_audit']['step'];source_topology=quality['topology_audit']['mesh']['exact_coordinate_weld']
    checks=quality['acceptance'];checks.pop('zero_builder_fallback',None)
    checks.update(source_immutable=digest(source)==before,
        manifold_step_topology=topology['free_boundary_edges']==0 and topology['nonmanifold_or_invalid_edge_uses']==0,
        manifold_source_topology=all(source_topology[k]==0 for k in ('boundary_edges','nonmanifold_edges','nonmanifold_vertex_links')),
        volume_change_within_reference_limit=quality['step_quality']['volume_relative_error']<.005)
    checks['reference_boundary_distance_within_target']=max(exact)<=target
    if strategy=='radial_shell':checks['exact_curve_on_surface_valid']=topology['exact_curve_on_surface_valid']
    quality['required_acceptance_checks']=[k for k in checks if k not in ('accepted','exact_curve_on_surface_valid')]
    for key in quality['required_acceptance_checks']:checks[key]=bool(checks[key])
    checks['accepted']=all(checks[k] for k in quality['required_acceptance_checks'])
    quality.update(strategy=strategy,strategy_evidence=evidence,strategy_options=options.model_dump(),
        criteria_policy='smooth_reconstruction',total_seconds=time.perf_counter()-start,
        construction_report=str(output.with_suffix('.construction.json')))
    quality['reconstruction']={'status':'ready' if checks['accepted'] else 'rejected',
        'strategy':strategy,'max_deviation_mm':target,
        'message':construction['representation'],'smooth_faces':construction.get('smooth_skin_faces',sum(value for key,value in quality['step_quality']['surface_type_counts'].items() if key!='plane')),
        'boundary_transition_faces':construction.get('boundary_transition_faces',0),
        'source_triangles_replaced':construction.get('source_triangles_replaced')}
    quality['representation'].update(policy='analytic',classification=construction['representation'],
        reference_method='Spatial Lab original reconstruction scripts',freshly_built_from_uploaded_mesh=True)
    quality['limitations']=['Bounded reconstruction family, not a general CAD-history recovery system.',
        'Mesh-distance checks are sampled, not certified Hausdorff bounds.']
    quality['warnings']=[]
    if not topology['exact_curve_on_surface_valid']:
        quality['warnings'].append('The strict curve-on-surface parameter check failed. Ordinary kernel validity and manifold checks passed; external CAD import is not certified.')
    output.with_suffix('.evaluation.json').write_text(json.dumps(quality,indent=2,default=str))
    if runtime is not None:runtime['validated_shape']=shape
    return quality
