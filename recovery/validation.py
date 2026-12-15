"""Independent mesh/STEP quality measurements, sampled rather than Hausdorff certified."""
from __future__ import annotations
from collections import Counter
from pathlib import Path
import hashlib,json
import numpy as np
import trimesh
import igl
from .occ_tools import read_step,faces_of,face_info,solid_checks
from .surface_proxy import surface_proxy,exact_surface_points


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source_health(mesh):
    from .mesh_repair import _parts
    parts=_parts(mesh)
    components=len(parts)
    negative_shells=sum(part.is_watertight and part.volume<0 for _,part in parts)
    edges=np.sort(mesh.edges,axis=1)
    _,inv,counts=np.unique(edges,axis=0,return_inverse=True,return_counts=True)
    sign=np.where(mesh.edges[:,0]<mesh.edges[:,1],1,-1);balance=np.zeros(len(counts),int)
    np.add.at(balance,inv,sign)
    return {'vertices':len(mesh.vertices),'triangles':len(mesh.faces),'edges':len(counts),
            'boundary_edges':int(sum(counts==1)),'nonmanifold_edges':int(sum(counts>2)),
            'inconsistent_winding_edges':int(sum(balance!=0)),'watertight':bool(mesh.is_watertight),
            'connected_components':components,'euler_characteristic':int(mesh.euler_number),
            'closed_orientable_genus':int((2*components-mesh.euler_number)//2) if mesh.is_watertight else None,
            'negative_closed_shell_components':int(negative_shells),
            'expected_material_solids':components-int(negative_shells) if mesh.is_watertight else None,
            'volume_mm3':float(mesh.volume),'surface_area_mm2':float(mesh.area),'bbox_mm':mesh.bounds.tolist()}


def statistics(distance,tolerance):
    return {'samples':len(distance),'mean_mm':float(np.mean(distance)),'rms_mm':float(np.sqrt(np.mean(distance**2))),
            'p95_mm':float(np.percentile(distance,95)),'p99_mm':float(np.percentile(distance,99)),
            'max_mm':float(max(distance)),'coverage_within_tolerance':float(np.mean(distance<=tolerance))}


def distances(points,vertices,faces):
    squared,ids,closest=igl.point_mesh_squared_distance(np.ascontiguousarray(points,dtype=float),np.ascontiguousarray(vertices,dtype=float),np.ascontiguousarray(faces,dtype=np.int64))
    return np.sqrt(np.maximum(0,squared)),ids,closest


class DistanceIndex:
    """Explicit reusable libigl AABB over an owned immutable mesh snapshot.

    No global cache: each index belongs to exactly one vertex/face snapshot.
    Default validation continues to use its existing one-shot distance calls.
    """
    def __init__(self,vertices,faces):
        self._vertices=np.array(vertices,dtype=np.float64,order='C',copy=True)
        self._faces=np.array(faces,dtype=np.int64,order='C',copy=True)
        if self._vertices.ndim!=2 or self._vertices.shape[1]!=3 or not len(self._vertices):raise ValueError('DistanceIndex needs nonempty 3D vertices')
        if self._faces.ndim!=2 or self._faces.shape[1]!=3 or not len(self._faces):raise ValueError('DistanceIndex needs nonempty triangle faces')
        if not np.isfinite(self._vertices).all():raise ValueError('DistanceIndex vertices must be finite')
        if self._faces.min()<0 or self._faces.max()>=len(self._vertices):raise ValueError('DistanceIndex face index outside vertex snapshot')
        self._vertices.setflags(write=False);self._faces.setflags(write=False)
        self._tree=igl.AABB();self._tree.init(self._vertices,self._faces)

    @property
    def vertices(self):return self._vertices.view()

    @property
    def faces(self):return self._faces.view()

    def query(self,points):
        points=np.ascontiguousarray(points,dtype=np.float64)
        if points.ndim!=2 or points.shape[1]!=3 or not np.isfinite(points).all():raise ValueError('DistanceIndex queries must be finite 3D points')
        squared,ids,closest=self._tree.squared_distance(self._vertices,self._faces,points)
        return np.sqrt(np.maximum(0,squared)),ids,closest


class ValidationReuse:
    """One-job, one-artifact numerical proxy/index; never stores native OCP state."""
    def __init__(self):
        self._key=None;self._index=None

    def capture(self,step_sha256,deflection,vertices,faces):
        self._key=(step_sha256,float(deflection));self._index=DistanceIndex(vertices,faces)
        return self._index

    def lookup(self,step_path,deflection):
        return self._index if self._key==(digest(step_path),float(deflection)) else None


def _stratified_indexes(labels,budget):
    """Deterministic coverage of every face, with proportional remaining slots."""
    labels=np.asarray(labels);groups,counts=np.unique(labels,return_counts=True)
    if budget>=len(labels):return np.arange(len(labels))
    if budget<len(groups):raise ValueError('Reverse budget cannot cover every CAD face')
    minimum=min(16,budget//len(groups));quota=np.minimum(counts,minimum)
    remaining=budget-int(quota.sum());capacity=counts-quota
    if remaining:
        fractional=capacity*(remaining/capacity.sum());extra=np.floor(fractional).astype(int)
        quota+=extra;left=budget-int(quota.sum())
        order=np.argsort(-(fractional-extra),kind='stable');quota[order[:left]]+=1
    order=np.argsort(labels,kind='stable');starts=np.r_[0,np.cumsum(counts)]
    return np.concatenate([order[start+np.linspace(0,count-1,int(number),dtype=int)]
        for start,count,number in zip(starts[:-1],counts,quota)])


def reverse_parameters(uv,faces,labels,vertex_faces,random_uv,random_faces,budget=None):
    """Select exact-surface evaluation sites without changing the CAD/proxy."""
    full=len(uv)+len(faces)+len(random_uv)
    if budget is None or budget>=full:
        return np.vstack([uv,uv[faces].mean(1),random_uv]),np.r_[vertex_faces,labels,random_faces],{
            'policy':'all proxy vertices and triangle centroids plus seeded area samples','available_points':full,'selected_points':full}
    if isinstance(budget,bool) or not isinstance(budget,int) or budget<=len(random_uv):
        raise ValueError('Reverse budget must exceed the seeded area sample count')
    requested_budget=budget
    minimum_coverage=2*max(len(np.unique(vertex_faces)),len(np.unique(labels)))
    budget=max(budget,len(random_uv)+minimum_coverage)
    available=budget-len(random_uv);vertex_budget=min(len(uv),available//2)
    triangle_budget=min(len(faces),available-vertex_budget)
    vertex_budget=min(len(uv),available-triangle_budget)
    vi=_stratified_indexes(vertex_faces,vertex_budget);ti=_stratified_indexes(labels,triangle_budget)
    points=np.vstack([uv[vi],uv[faces[ti]].mean(1),random_uv]);face_ids=np.r_[vertex_faces[vi],labels[ti],random_faces]
    return points,face_ids,{'policy':'fixed budget: per-face stratified proxy vertices/centroids plus seeded area samples',
        'available_points':full,'selected_points':len(points),'requested_budget':requested_budget,'face_coverage_expanded_budget':budget,
        'selected_proxy_vertices':len(vi),'selected_proxy_centroids':len(ti),'seeded_area_samples':len(random_uv),
        'faces_covered_by_vertices':len(np.unique(vertex_faces[vi])),'faces_covered_by_centroids':len(np.unique(labels[ti])),
        'limitation':'Deterministic sampled evidence; unselected proxy points are not tested. This is not a global deviation bound.'}


def validate(mesh_path,step_path,tolerance=.01,samples=20000,proxy_deflection=.001,upstream=None,reuse=None,shape_observer=None,reverse_budget=None,timings=None,shape_reader=None,proxy_angle=.06):
    import time
    start=phase=time.perf_counter()
    def mark(name):
        nonlocal phase
        now=time.perf_counter()
        if timings is not None:timings[name]=now-phase
        phase=now
    from OCP.TopExp import TopExp
    from OCP.TopAbs import TopAbs_VERTEX,TopAbs_EDGE,TopAbs_FACE,TopAbs_WIRE
    from OCP.TopTools import TopTools_IndexedMapOfShape
    from OCP.BRep import BRep_Tool
    from OCP.TopoDS import TopoDS
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    step_key=digest(step_path) if reuse is not None else None
    source=trimesh.load(str(mesh_path),force='mesh',process=True)
    health=source_health(source)
    shape=(shape_reader or read_step)(step_path)
    if shape_observer is not None:shape_observer(shape)
    mark('read_source_and_step_seconds')
    checks=solid_checks(shape)
    infos=[face_info(face) for face in faces_of(shape)]
    counts=Counter(i['type'] for i in infos)
    bb=Bnd_Box();BRepBndLib.AddOptimal_s(shape,bb,False,False)
    bounds=np.asarray(bb.Get()).reshape(2,3)
    vertex_tolerances=[];edge_tolerances=[];topology={}
    for kind,key,cast,out in [(TopAbs_VERTEX,'vertices',TopoDS.Vertex_s,vertex_tolerances),(TopAbs_EDGE,'edges',TopoDS.Edge_s,edge_tolerances),(TopAbs_FACE,'faces',TopoDS.Face_s,[])]:
        mapping=TopTools_IndexedMapOfShape();TopExp.MapShapes_s(shape,kind,mapping);topology[key]=mapping.Extent()
        for i in range(1,mapping.Extent()+1):out.append(float(BRep_Tool.Tolerance_s(cast(mapping.FindKey(i)))))
    from .cad_topology import face_boundary_components
    wire_holes=0;boundary_connectivity_corrections=[]
    for face_index,face in enumerate(faces_of(shape)):
        wires,components=face_boundary_components(face)
        wire_holes+=max(0,components-1)
        if wires!=components:
            boundary_connectivity_corrections.append({'face_index':face_index,'wires':wires,
                                                     'connected_boundary_components':components})
    edge_map=TopTools_IndexedMapOfShape();TopExp.MapShapes_s(shape,TopAbs_EDGE,edge_map)
    degenerate=sum(BRep_Tool.Degenerated_s(TopoDS.Edge_s(edge_map.FindKey(i))) for i in range(1,edge_map.Extent()+1))
    brep_euler=topology['vertices']-(topology['edges']-degenerate)+topology['faces']-wire_holes
    brep_genus=(2*checks['shells']-brep_euler)//2 if checks['closed_solid'] else None
    mark('cad_properties_seconds')
    proxy_partitioning={}
    vertices,faces,labels,uv,vertex_faces,adaptors,missing_proxy=surface_proxy(shape,proxy_deflection,partition_c0=True,diagnostics=proxy_partitioning,angular_deflection=proxy_angle)
    mark('surface_proxy_seconds')
    candidate_index=reuse.capture(step_key,proxy_deflection,vertices,faces) if reuse is not None else None
    rebuilt=trimesh.Trimesh(vertices,faces,process=False)
    src_random,_=trimesh.sample.sample_surface(source,samples,seed=73)
    dst_random,selected_triangles=trimesh.sample.sample_surface(rebuilt,samples,seed=74)
    barycentric=trimesh.triangles.points_to_barycentric(vertices[faces[selected_triangles]],dst_random)
    random_uv=np.sum(uv[faces[selected_triangles]]*barycentric[...,None],axis=1)
    dst_uv,dst_face_ids,reverse_sampling=reverse_parameters(uv,faces,labels,vertex_faces,random_uv,labels[selected_triangles],reverse_budget)
    src_points=np.vstack([source.vertices,source.triangles_center,src_random])
    dst_points=exact_surface_points(dst_uv,dst_face_ids,adaptors)
    mark('sample_and_exact_surface_evaluation_seconds')
    forward,forward_ids,forward_closest=candidate_index.query(src_points) if candidate_index is not None else distances(src_points,vertices,faces)
    reverse,reverse_ids,reverse_closest=distances(dst_points,source.vertices,source.faces)
    mark('bidirectional_distance_seconds')
    boundary_proxy_bound=max((item.get('proxy_error_bound_mm',0.) for item in missing_proxy),default=0.)
    worst_src=int(np.argmax(forward));worst_dst=int(np.argmax(reverse))
    raw=upstream or {}
    fallback=raw.get('faces_fallback')
    unresolved=raw.get('unresolved_faces')
    checks.update({'surface_type_counts':dict(counts),'topology':topology,
                   'max_vertex_tolerance_mm':max(vertex_tolerances,default=0.),'max_edge_tolerance_mm':max(edge_tolerances,default=0.),
                   'bbox_mm':bounds.tolist(),'bbox_max_coordinate_delta_mm':float(np.max(abs(bounds-source.bounds))),
                   'volume_relative_error':abs(checks['volume']-source.volume)/abs(source.volume),
                   'surface_area_mm2':float(sum(i['area'] for i in infos)),
                   'surface_type_area_mm2':{kind:float(sum(i['area'] for i in infos if i['type']==kind)) for kind in counts},
                   'face_reduction_fraction':1-len(infos)/len(source.faces),
                   'brep_euler_characteristic':int(brep_euler),'brep_closed_orientable_genus':brep_genus,'euler_method':'shared BRep V - nondegenerate E + F minus additional disconnected native boundary components; wires sharing a native vertex are one boundary component; total boundary genus = shell count minus Euler/2; no coordinate welding', 'boundary_connectivity_corrections':boundary_connectivity_corrections,
                   'mesh_proxy_euler_characteristic':None,
                   'mesh_proxy_closed_orientable_genus':None})
    report={'source':str(mesh_path),'source_sha256':digest(mesh_path),'step':str(step_path),'step_sha256':digest(step_path),
            'units':'assumed mm; STL has no units','target_tolerance_mm':tolerance,'source_health':health,'step_quality':checks,
            'fidelity':{'method':'libigl point-to-triangle distance; source vertices, triangle centroids and seeded area samples in both directions',
                        'random_samples_per_direction':samples,'seed':[73,74],'step_proxy_deflection_mm':proxy_deflection,'step_proxy_angular_deflection_rad':proxy_angle,'proxy_partitioning':proxy_partitioning,'missing_face_proxy_replacements':missing_proxy,'reverse_points':'UV interpolated on tessellated face domain, evaluated on exact OCP surface','reverse_sampling':reverse_sampling,
                        'limitation':'Sampled surface comparison, not a certified global Hausdorff bound. STEP is represented by an OCP tessellation; proxy deflection is additional approximation.',
                        'mesh_to_step_proxy':statistics(forward,tolerance),'step_surface_to_mesh':statistics(reverse,tolerance),
                        'worst_mesh_point_mm':src_points[worst_src].tolist(),'worst_step_face_index':int(labels[forward_ids[worst_src]]),
                        'worst_step_proxy_point_mm':dst_points[worst_dst].tolist(),'worst_source_triangle':int(reverse_ids[worst_dst])},
            'representation':{'fallback_region_count':fallback,'unresolved_region_count':unresolved,
                              'unresolved_mesh_area_pct':raw.get('unresolved_area_pct'),
                              'classification':'analytic_and_bspline_with_unresolved_planar_regions' if unresolved else ('analytic_and_bspline' if counts.get('bspline',0) else 'analytic'),
                              'fully_recovered_original_CAD_claimed':False}}
    report['acceptance']={'valid_complete_solid':bool(checks['closed_solid'] and checks['solids']>=1 and checks['free_edges']==0),
                          'sampled_fidelity_within_target':bool(max(forward)+boundary_proxy_bound<=tolerance and max(reverse)+boundary_proxy_bound<=tolerance),
                          'has_recovered_curved_faces':bool(sum(counts.get(k,0) for k in ('cylinder','cone','sphere','torus','bspline'))>0),
                          'zero_builder_fallback':fallback==0,
                          'source_topology_preserved':bool(brep_genus==health['closed_orientable_genus'] and checks['shells']==health['connected_components'] and checks['solids']==health['expected_material_solids'])}
    report['acceptance']['accepted']=all(v for k,v in report['acceptance'].items() if k!='source_topology_preserved')
    report['fidelity']['collapsed_boundary_proxy_error_bound_mm']=boundary_proxy_bound
    report['fidelity']['mesh_to_step_max_with_proxy_bound_mm']=float(max(forward)+boundary_proxy_bound)
    report['fidelity']['step_to_mesh_max_with_proxy_bound_mm']=float(max(reverse)+boundary_proxy_bound)
    if timings is not None:timings['total_seconds']=time.perf_counter()-start
    return report


def main():
    import argparse
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('mesh',type=Path);parser.add_argument('step',type=Path)
    parser.add_argument('--report',type=Path,required=True);parser.add_argument('--tolerance',type=float,default=.01)
    parser.add_argument('--upstream-report',type=Path);parser.add_argument('--samples',type=int,default=20000)
    args=parser.parse_args();raw=json.loads(args.upstream_report.read_text()) if args.upstream_report else None
    report=validate(args.mesh,args.step,args.tolerance,args.samples,upstream=raw)
    args.report.write_text(json.dumps(report,indent=2,default=lambda v:v.tolist() if hasattr(v,'tolist') else str(v)))
    print(json.dumps({'acceptance':report['acceptance'],'step_quality':report['step_quality'],'fidelity':report['fidelity']},indent=2))

if __name__=='__main__':main()
