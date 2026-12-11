"""Faithful bounded faceted STEP solids, distinct from smooth CAD recovery."""
from pathlib import Path
import json,time
import numpy as np

MAX_FACETED_TRIANGLES=50000
REQUIRED_CHECKS=['valid_complete_solid','sampled_fidelity_within_target','source_topology_preserved',
                 'manifold_step_topology','manifold_source_topology','source_immutable','exact_curve_on_surface_valid']


def recover_faceted(mesh_path,step_path,tolerance=.01,samples=20000,progress=None,runtime=None):
    from mesh2cad.segment import load_mesh
    from .fit_mesh import fitting_mesh

    source, step_path = Path(mesh_path), Path(step_path)
    emit = progress or (lambda *args: None)
    mesh = load_mesh(str(source))
    step_path.parent.mkdir(parents=True, exist_ok=True)
    with fitting_mesh(source, mesh, step_path, MAX_FACETED_TRIANGLES, emit) as (fit_path, fit_report):
        if fit_report is not None:
            mesh = load_mesh(str(fit_path))
        return _build_faceted(source, step_path, mesh, fit_report, tolerance, samples, emit, runtime)


def _build_faceted(mesh_path,step_path,mesh,fit_report,tolerance,samples,emit,runtime):
    from mesh2cad.brep import Builder,write_step,P,D
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeFace,BRepBuilderAPI_MakeSolid
    from OCP.TopoDS import TopoDS_Shell,TopoDS_Compound
    from OCP.gp import gp_Pln,gp_Ax3
    from OCP.BRepCheck import BRepCheck_Analyzer
    from .validation import validate,digest,source_health
    from .topology_audit import stl_audit,step_audit
    mesh_path=Path(mesh_path);step_path=Path(step_path);start=time.perf_counter()
    before=digest(mesh_path)
    health=source_health(mesh)
    audit=stl_audit(mesh_path);topo=audit['exact_coordinate_weld']
    if (not health['watertight'] or health['inconsistent_winding_edges'] or health['negative_closed_shell_components']
        or topo['nonmanifold_vertex_links'] or topo['nonmanifold_edges'] or topo['duplicate_triangles']):
        raise ValueError('Faceted STEP requires closed, consistently oriented manifold meshes without nested cavity shells or duplicate triangles')
    if not np.isfinite(mesh.vertices).all() or np.any(mesh.area_faces<=1e-14):raise ValueError('Faceted STEP requires finite nondegenerate triangles')
    emit('faceted_build',f'Building planar CAD faces from {len(mesh.faces):,} triangles')
    builder=Builder(mesh,[],1e-7);builder.ctol=builder.vtol=1e-7;builder.vtx={};builder.seg_edges={}
    compound=TopoDS_Compound();builder.B.MakeCompound(compound)
    # Connected components are separated only by source adjacency; no fitting,
    # sewing, fuzzy joining, hole filling or feature substitution occurs here.
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    adjacent=mesh.face_adjacency
    graph=coo_matrix((np.ones(len(adjacent)),(adjacent[:,0],adjacent[:,1])),shape=(len(mesh.faces),)*2)
    count,labels=connected_components(graph,directed=False)
    for component in range(count):
        shell=TopoDS_Shell();builder.B.MakeShell(shell)
        for index in np.flatnonzero(labels==component):
            a,b,c=map(int,mesh.faces[index]);points=mesh.vertices[[a,b,c]]
            wire=BRepBuilderAPI_MakeWire()
            for u,v in ((a,b),(b,c),(c,a)):
                edge=builder._seg_edge(u,v)
                if edge is None:raise RuntimeError('Cannot construct a source triangle edge')
                wire.Add(edge)
            if not wire.IsDone():raise RuntimeError('Cannot construct a source triangle wire')
            normal=np.cross(points[1]-points[0],points[2]-points[0]);normal/=np.linalg.norm(normal)
            axis=points[1]-points[0];axis/=np.linalg.norm(axis)
            face=BRepBuilderAPI_MakeFace(gp_Pln(gp_Ax3(P(points.mean(0)),D(normal),D(axis))),wire.Wire(),True)
            if not face.IsDone():raise RuntimeError('Cannot construct a faithful triangle face')
            builder.B.Add(shell,face.Face())
        shell.Closed(True)
        solid=BRepBuilderAPI_MakeSolid(shell)
        if not solid.IsDone():raise RuntimeError('Source shell could not form a solid')
        builder.B.Add(compound,solid.Solid())
    if not BRepCheck_Analyzer(compound).IsValid():raise RuntimeError('Faceted CAD construction is invalid')
    from .planar_consolidation import consolidate_planar
    emit('faceted_consolidate','Consolidating strictly coplanar faces for CAD editing')
    consolidated,consolidation=consolidate_planar(compound)
    step_path.parent.mkdir(parents=True,exist_ok=True)
    raw={'input':str(mesh_path),'output':str(step_path),'triangles':len(mesh.faces),'policy':'faceted',
         'faces_ok':len(mesh.faces),'faces_fallback':0,'fallback_regions':[],'unresolved_faces':0,
         'source_triangle_geometry_preserved':fit_report is None,'fitting_performed':False,'sewing_performed':False,'sewing_tolerance_mm':None,
         'planar_consolidation':consolidation}
    if fit_report is not None:raw['fit_mesh']=fit_report
    raw_path=step_path.with_suffix('.construction.json')
    for attempt,shape in enumerate((consolidated,compound)):
        emit('write_step','Writing faithful planar CAD STEP')
        if not write_step(shape,str(step_path),tolerance=1e-7):raise RuntimeError('Faceted STEP writer failed')
        raw['construction_seconds']=time.perf_counter()-start
        raw['source_triangle_faces_preserved']=fit_report is None and not consolidation['used']
        raw_path.write_text(json.dumps(raw,indent=2))
        emit('validate','Reimporting STEP and measuring it against the full working mesh')
        shapes=[];quality=validate(mesh_path,step_path,tolerance,samples,upstream=raw,shape_observer=shapes.append)
        emit('topology','Checking exact serialized planar geometry and source topology')
        step_topo=step_audit(step_path,shape=shapes[0])
        # A reduced fit can legitimately exceed the target. Coplanar
        # consolidation does not recover geometry removed by decimation.
        required_candidate=(quality['acceptance']['valid_complete_solid']
                            and (fit_report is not None or quality['acceptance']['sampled_fidelity_within_target'])
                            and quality['acceptance']['source_topology_preserved'] and step_topo['exact_curve_on_surface_valid']
                            and step_topo['free_boundary_edges']==0 and step_topo['nonmanifold_or_invalid_edge_uses']==0)
        if required_candidate or not consolidation['used'] or attempt:
            break
        # A consolidation is optional. Never lose a previously valid literal
        # source representation because a CAD writer/importer dislikes a merge.
        consolidation['used']=False;consolidation['serialized_rejected']=True
        consolidation['reason']='Merged candidate failed independent serialized checks; retaining unmerged source faces'
        consolidation['output_faces']=len(mesh.faces)
    quality['topology_audit']={'mesh':audit,'step':step_topo}
    checks=quality['acceptance']
    checks['manifold_step_topology']=step_topo['free_boundary_edges']==0 and step_topo['nonmanifold_or_invalid_edge_uses']==0
    checks['manifold_source_topology']=topo['boundary_edges']==0 and topo['nonmanifold_edges']==0 and topo['nonmanifold_vertex_links']==0
    checks['source_immutable']=digest(mesh_path)==before
    checks['exact_curve_on_surface_valid']=step_topo['exact_curve_on_surface_valid']
    quality['criteria_policy']='faceted_source_fidelity';quality['required_acceptance_checks']=REQUIRED_CHECKS.copy()
    checks['accepted']=all(checks.get(key) is True for key in REQUIRED_CHECKS)
    quality['representation'].update(classification='simplified_faceted_solid' if fit_report else 'faithful_faceted_solid',policy='faceted',
        not_an_all_analytic_reconstruction=True,preserved_source_patch_union_area_pct=None if fit_report else 100.,
        smooth_surfaces_recovered=False,description='Source geometry represented as planar CAD faces; strict coplanar regions consolidated when valid; no recovered design history or smooth curves',planar_consolidation=consolidation)
    if fit_report is not None:
        quality['fit_mesh']=fit_report
        quality['representation']['description']='Planar CAD faces reconstructed from a reduced working copy and measured against the full mesh.'
    quality['construction_report']=str(raw_path);quality['total_seconds']=time.perf_counter()-start
    if runtime is not None:runtime['validated_shape']=shapes[0]
    step_path.with_suffix('.evaluation.json').write_text(json.dumps(quality,indent=2,default=str))
    return quality
