"""Conservative, auditable print-mesh cleanup on an immutable source copy.

No arbitrary surface reconstruction, tolerance welding, part fusion or large
hole closure is performed. Unsupported defects remain explicit diagnostics.
"""
from pathlib import Path
import hashlib,json
from collections import defaultdict
import numpy as np
import trimesh
from pydantic import BaseModel,ConfigDict,Field
from .topology_audit import weld,mesh_incidence


class MeshRepairPlan(BaseModel):
    model_config=ConfigDict(extra='forbid',frozen=True,allow_inf_nan=False)
    fill_small_holes:bool=True
    max_hole_edges:int=Field(default=4,ge=3,le=4)
    max_hole_diameter_ratio:float=Field(default=.05,gt=0,le=.05)
    discard_small_open_components:bool=True
    max_discarded_open_area_fraction:float=Field(default=.05,ge=0,le=.05)


def _digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _indexed(mesh):
    v,f=weld(np.asarray(mesh.vertices),np.asarray(mesh.faces),0.)
    return trimesh.Trimesh(v,f,process=False)


def _edge_users(faces):
    users=defaultdict(list)
    for fi,(a,b,c) in enumerate(np.asarray(faces)):
        for a,b in ((a,b),(b,c),(c,a)):
            users[tuple(sorted((int(a),int(b))))].append((fi,int(a),int(b)))
    return users


def _parts(mesh):
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    rows=[];cols=[]
    for users in _edge_users(mesh.faces).values():
        for other in users[1:]:rows.extend([users[0][0],other[0]]);cols.extend([other[0],users[0][0]])
    graph=coo_matrix((np.ones(len(rows)),(rows,cols)),shape=(len(mesh.faces),len(mesh.faces))).tocsr()
    count,labels=connected_components(graph,directed=False)
    order = np.argsort(labels, kind='stable')
    boundaries = np.r_[0, np.cumsum(np.bincount(labels, minlength=count))]
    parts = []
    for start, end in zip(boundaries[:-1], boundaries[1:]):
        ids = order[start:end]
        faces = np.asarray(mesh.faces)[ids]
        vertices,inverse=np.unique(faces,return_inverse=True)
        part=trimesh.Trimesh(np.asarray(mesh.vertices)[vertices],inverse.reshape(-1,3),process=False)
        parts.append((ids,part))
    return parts


def _closed(topology):
    return topology['triangles']>0 and all(topology[key]==0 for key in
        ('boundary_edges','nonmanifold_edges','nonmanifold_vertex_links','inconsistent_winding_edges','duplicate_triangles','collapsed_index_triangles'))


def _nesting(parts):
    """Closed-shell containment parity preserves intentional enclosed voids."""
    import igl
    if len(parts)>128:return None
    depths=[]
    for index,(_,part) in enumerate(parts):
        depth=0;ambiguous=False
        probes=np.asarray(part.vertices)[np.linspace(0,len(part.vertices)-1,min(7,len(part.vertices)),dtype=int)]
        for other_index,(_,other) in enumerate(parts):
            if index==other_index:continue
            if not (np.all(part.bounds[0]>=other.bounds[0]) and np.all(part.bounds[1]<=other.bounds[1])):continue
            winding=abs(igl.winding_number(np.asarray(other.vertices),np.asarray(other.faces),probes))
            if np.all(winding>.9):depth+=1
            elif not np.all(winding<.1):ambiguous=True
        depths.append(None if ambiguous else depth)
    return depths


def inspect_mesh(mesh):
    indexed=_indexed(mesh);topology=mesh_incidence(indexed.vertices,indexed.faces)
    triangles=np.asarray(indexed.triangles)
    zero_area=int(np.sum(np.linalg.norm(np.cross(triangles[:,1]-triangles[:,0],triangles[:,2]-triangles[:,0]),axis=1)==0))
    parts=_parts(indexed);closed=sum(_closed(mesh_incidence(part.vertices,part.faces)) for _,part in parts)
    return {'triangles':len(indexed.faces),'vertices':len(indexed.vertices),'components':len(parts),
            'closed_components':closed,'watertight':_closed(topology) and zero_area==0,'zero_area_triangles':zero_area,
            'boundary_edges':topology['boundary_edges'],'nonmanifold_edges':topology['nonmanifold_edges'],
            'nonmanifold_vertices':topology['nonmanifold_vertex_links'],
            'inconsistent_winding_edges':topology['inconsistent_winding_edges'],
            'duplicate_triangles':topology['duplicate_triangles'],'collapsed_triangles':topology['collapsed_index_triangles'],
            'bbox_mm':indexed.bounds.tolist(),'surface_area_mm2':float(indexed.area),
            'self_intersections':'not tested; topological closure is not a manufacturing certification'}


def _small_holes(mesh,plan):
    users=_edge_users(mesh.faces);outgoing=defaultdict(list);incoming=defaultdict(list)
    for edge in users.values():
        if len(edge)==1:
            _,a,b=edge[0];outgoing[a].append(b);incoming[b].append(a)
    visited=set();additions=[];operations=[];diag=float(np.linalg.norm(np.ptp(mesh.vertices,axis=0)))
    for seed in list(outgoing):
        if seed in visited:continue
        loop=[];current=seed
        while current not in loop and len(outgoing[current])==1 and len(incoming[current])==1:
            loop.append(current);current=outgoing[current][0]
            if current==seed:break
        visited.update(loop)
        if current!=seed or not 3<=len(loop)<=plan.max_hole_edges:continue
        points=np.asarray(mesh.vertices)[loop];delta=points[:,None]-points[None,:]
        if len(loop)==3 and np.linalg.norm(np.cross(points[1]-points[0],points[2]-points[0]))==0:continue
        diameter=float(np.linalg.norm(delta,axis=2).max())
        if diameter>plan.max_hole_diameter_ratio*diag:continue
        centered=points-points.mean(0);_,_,basis=np.linalg.svd(centered,full_matrices=False)
        if np.max(abs(centered@basis[-1]))>max(diag*1e-7,1e-9):continue
        if len(loop)==4:
            xy=centered@basis[:2].T;turns=[]
            for i in range(4):
                a=xy[(i+1)%4]-xy[i];b=xy[(i+2)%4]-xy[(i+1)%4];turns.append(a[0]*b[1]-a[1]*b[0])
            if not (all(t>0 for t in turns) or all(t<0 for t in turns)):continue
        reverse=loop[::-1]
        triangles=[reverse] if len(loop)==3 else trimesh.geometry.triangulate_quads(np.asarray([reverse])).tolist()
        additions.extend(triangles)
        operations.append({'operation':'fill_small_boundary_loop','description':'Filled a small planar triangle/quad boundary loop.',
                           'boundary_vertex_ids':loop,'diameter_mm':diameter,'added_triangles':len(triangles)})
    if additions:mesh.faces=np.vstack([mesh.faces,np.asarray(additions,dtype=int)])
    return operations


def repair_mesh(mesh,plan=None):
    plan=MeshRepairPlan() if plan is None else plan
    if not isinstance(plan,MeshRepairPlan):raise TypeError('validated MeshRepairPlan required')
    working=_indexed(mesh);before=inspect_mesh(working);operations=[]
    if before['watertight']:
        # The incidence audit already proves no duplicate, collapsed, open,
        # nonmanifold or inconsistently wound faces exist. Only containment
        # orientation remains; don't rebuild and re-audit unchanged topology.
        parts=_parts(working);depths=_nesting(parts)
        if depths is not None and all(depth is not None and ((part.volume<0)==(depth%2==1))
                                      for (_,part),depth in zip(parts,depths)):
            return working,{'status':'ready','usable_mesh':True,'changed':False,
                'message':'Mesh is already closed and manifold.','plan':plan.model_dump(),
                'before':before,'after':dict(before),'operations':[],
                'closed_shell_nesting_depths':depths,'nested_cavity_boundaries_preserved':True,
                'parts_merged':False,'large_openings_filled':False,'tolerance_welding_used':False,
                'limitations':['Topological repair only; self-intersections, wall thickness and manufacturing suitability are not certified.',
                               'Small added patches and excluded open components are reported for inspection; their original design role is not asserted.']}
    faces=np.asarray(working.faces);tri=np.asarray(working.vertices)[faces]
    area2=np.linalg.norm(np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=1)
    good=(faces[:,0]!=faces[:,1])&(faces[:,1]!=faces[:,2])&(faces[:,2]!=faces[:,0])&(area2>0)
    if not good.all():
        operations.append({'operation':'remove_zero_area_faces','description':'Removed exactly collapsed or zero-area triangles.',
                           'count':int((~good).sum()),'triangle_indices':np.flatnonzero(~good).tolist()})
        working.update_faces(good)
    if len(working.faces):
        unique=working.unique_faces()
        if not unique.all():
            operations.append({'operation':'remove_duplicate_faces','description':'Removed exact duplicate triangles.',
                               'count':int((~unique).sum()),'triangle_indices':np.flatnonzero(~unique).tolist()})
            working.update_faces(unique)
    if not len(working.faces):raise ValueError('No nondegenerate mesh remains after cleanup')
    old=np.asarray(working.faces).copy();trimesh.repair.fix_winding(working)
    changed=int(np.any(old!=working.faces,axis=1).sum())
    if changed:operations.append({'operation':'fix_winding','description':'Made neighboring triangle orientation consistent.','triangles_reoriented':changed})
    if plan.fill_small_holes:operations.extend(_small_holes(working,plan))
    parts=_parts(working);closed=[];opened=[]
    for ids,part in parts:
        topology=mesh_incidence(part.vertices,part.faces)
        (closed if _closed(topology) else opened).append((ids,part))
    if plan.discard_small_open_components and closed and opened:
        fraction=float(sum(part.area for _,part in opened)/max(working.area,1e-30))
        if fraction<=plan.max_discarded_open_area_fraction:
            ids=np.concatenate([ids for ids,_ in opened]);keep=np.ones(len(working.faces),dtype=bool);keep[ids]=False
            operations.append({'operation':'remove_small_open_components','description':'Excluded separate small open surface components; all closed parts were retained.',
                               'components_removed':len(opened),'triangles_removed':len(ids),'surface_area_fraction':fraction,
                               'triangle_indices':ids.tolist(),'design_role_inferred':False})
            working.update_faces(keep)
    # Outward orientation is established only for closed components. Open
    # sheets do not have a meaningful solid volume and are not guessed.
    flips=[]
    closed_parts=[(ids,part) for ids,part in _parts(working) if _closed(mesh_incidence(part.vertices,part.faces))]
    depths=_nesting(closed_parts)
    if depths is not None:
        for (ids,part),depth in zip(closed_parts,depths):
            if depth is not None and ((part.volume<0)!=(depth%2==1)):flips.extend(ids.tolist())
    if flips:
        faces=np.asarray(working.faces).copy();faces[flips]=faces[flips][:,::-1];working.faces=faces
        operations.append({'operation':'orient_closed_parts','description':'Corrected closed-shell orientation while preserving nested cavity boundaries.',
                           'triangles_reoriented':len(flips)})
    working.remove_unreferenced_vertices();after=inspect_mesh(working);usable=bool(after['watertight'] and after['closed_components']==after['components'])
    status='ready' if usable else ('partial' if operations else 'unresolved')
    message=('Cleaned mesh is closed and manifold.' if operations else 'Mesh is already closed and manifold.') if usable else 'Open or nonmanifold regions remain; the original is preserved.'
    return working,{'status':status,'usable_mesh':usable,'changed':bool(operations),'message':message,
                    'plan':plan.model_dump(),'before':before,'after':after,'operations':operations,
                    'closed_shell_nesting_depths':depths,'nested_cavity_boundaries_preserved':True,
                    'parts_merged':False,'large_openings_filled':False,'tolerance_welding_used':False,
                    'limitations':['Topological repair only; self-intersections, wall thickness and manufacturing suitability are not certified.',
                                   'Small added patches and excluded open components are reported for inspection; their original design role is not asserted.']}


def repair_mesh_file(source_path,output_path,report_path,plan=None):
    source_path,output_path,report_path=map(Path,(source_path,output_path,report_path))
    if source_path.resolve()==output_path.resolve():raise ValueError('Repair cannot overwrite its source')
    before=_digest(source_path);mesh=trimesh.load(str(source_path),force='mesh',process=False)
    repaired,report=repair_mesh(mesh,plan)
    if report['changed']:
        output_path.write_bytes(trimesh.exchange.stl.export_stl(repaired))
        actual=inspect_mesh(trimesh.load(str(output_path),force='mesh',process=False))
    else:
        # The accepted runtime reuses health only for a byte-identical copy.
        output_path.write_bytes(source_path.read_bytes())
        actual=report['after']
    report['after']=actual
    if not actual['watertight'] or actual['closed_components']!=actual['components']:
        report.update(status='partial' if report['changed'] else 'unresolved',usable_mesh=False,
                      message='Open or nonmanifold regions remain; the original is preserved.')
    report.update(source_sha256=before,repaired_sha256=_digest(output_path),source_immutable=_digest(source_path)==before)
    if not report['source_immutable']:raise RuntimeError('Mesh repair source changed')
    report_path.write_text(json.dumps(report,indent=2),encoding='utf-8')
    return report
