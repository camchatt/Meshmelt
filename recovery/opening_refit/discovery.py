"""Source-derived support-loop graph. Evidence only; never edits geometry.

Reuses Meshmelt planar-section topology and inward cylindrical-wall detection.
No stock preset, file identity, saved CAD or manually selected model region.
"""
from collections import defaultdict
import time
import numpy as np
from scipy.optimize import least_squares
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from .outlines import planar_sections
from .wall_bore import detect


def frame(normal):
    z = np.asarray(normal, float); z = z / np.linalg.norm(z)
    helper = np.eye(3)[int(np.argmin(abs(z)))]
    x = np.cross(helper, z); x /= np.linalg.norm(x)
    return np.column_stack((x, np.cross(z, x), z))


def edges(loop):
    return {tuple(sorted((int(a), int(b)))) for a,b in zip(loop,np.roll(loop,-1))}


def area(p):
    return abs(float(p[:,0] @ np.roll(p[:,1],-1)-p[:,1] @ np.roll(p[:,0],-1))) * .5


def inside(points, polygon):
    # Boundary loops are disjoint. Test every candidate vertex against outer loop.
    a, b = polygon, np.roll(polygon,-1,axis=0)
    x, y = points[:,0,None], points[:,1,None]
    crossing = (a[:,1] > y) != (b[:,1] > y)
    denominator=b[:,1]-a[:,1]
    hit=a[:,0]+(y-a[:,1])*np.divide(b[:,0]-a[:,0],denominator,
                                  out=np.zeros_like(denominator),where=denominator!=0)
    return np.all(np.count_nonzero(crossing & (x < hit),axis=1)%2 == 1)


def profile(points, basis, tolerance):
    p = np.asarray(points) @ basis[:,:2]
    center=p.mean(0)
    # Equal weighting of vertices is only proposal fitting, not final CAD validation.
    radius=float(np.linalg.norm(p-center,axis=1).mean())
    fit=least_squares(lambda s:np.linalg.norm(p-s[:2],axis=1)-s[2], [*center,radius])
    if fit.x[2]>tolerance and np.max(abs(fit.fun))<=tolerance:
        c=fit.x[:2]
        return {'kind':'circle','center_2d':c.tolist(),'radius_mm':float(fit.x[2]),
                'half_length_mm':0.,'residual_mm':float(np.max(abs(fit.fun)))}
    _,_,v=np.linalg.svd(p-center,full_matrices=False)
    axes=v.T; local=(p-center)@axes
    span=np.ptp(local,axis=0); seed=[0.,0.,max(0.,(span[0]-span[1])/2),span[1]/2]
    def error(s):
        return np.hypot(np.maximum(abs(local[:,0]-s[0])-s[2],0),local[:,1]-s[1])-s[3]
    fit=least_squares(error,seed,bounds=([-np.inf,-np.inf,0.,0.],np.inf))
    if fit.x[2]>tolerance and fit.x[3]>tolerance and np.max(abs(fit.fun))<=tolerance:
        c=center+axes@fit.x[:2]
        return {'kind':'capsule','center_2d':c.tolist(),'radius_mm':float(fit.x[3]),
                'half_length_mm':float(fit.x[2]),'long_axis_world':(basis[:,:2]@axes[:,0]).tolist(),
                'residual_mm':float(np.max(abs(fit.fun)))}
    return {'kind':'unclassified','residual_mm':float(np.max(abs(fit.fun)))}


def discover(mesh, tolerance=.001, max_triangles=100000, max_planes=256, max_loops=256, max_axes=6):
    started=time.perf_counter()
    report={'schema_version':1,'authority':'recognition evidence only; no geometry changes',
            'status':'unsupported','supports':[],'openings':[],'connections':[],'cylindrical_walls':[],
            'limitations':['Bounded planar-loop and cylindrical-wall recognition; no complete feature history.',
                          'An unpaired opening or detected wall does not authorize a Boolean cut.',
                          'Profile and wall residuals are sampled evidence, not global fit bounds.']}
    if not np.isfinite(tolerance) or tolerance<=0 or tolerance>=.1:
        raise ValueError('Expected positive submillimetre recognition tolerance')
    if not mesh.is_volume or mesh.body_count!=1 or len(mesh.faces)>max_triangles:
        report['reason']='Requires one oriented closed source within recognition budget'
        return report
    sections=planar_sections(mesh,precision=min(tolerance*.1,1e-5),min_triangles=8,min_area=.005*mesh.area)
    report['planar_patch_count']=len(sections)
    # Curved walls contain flat chord strips; only holed or broad supports
    # participate in feature-loop recognition. Keep other triangles as walls.
    sections=[q for q in sections if len(q.loops)>1 or q.area>=.005*mesh.area]
    if len(sections)>max_planes:
        report['reason']='Planar support budget exceeded';report['support_count']=len(sections)
        return report
    membership=np.full(len(mesh.faces),-1,int)
    owners=defaultdict(list)
    for i,face in enumerate(mesh.faces):
        for a,b in zip(face,np.roll(face,-1)):
            owners[tuple(sorted((int(a),int(b))))].append(i)
    openings=[]
    for index,section in enumerate(sections):
        if len(section.loops)>1:
            membership[section.triangles]=index
        basis=frame(section.normal)
        polys=[mesh.vertices[loop]@basis[:,:2] for loop in section.loops]
        outer=int(np.argmax([area(p) for p in polys]))
        report['supports'].append({'id':index,'area_mm2':section.area,'normal_world':section.normal.tolist(),
                                    'origin_world_mm':section.origin.tolist(),'triangle_count':len(section.triangles),
                                    'inner_loop_count':len(section.loops)-1})
        for li,loop in enumerate(section.loops):
            if li==outer or len(loop)<6 or not inside(polys[li],polys[outer]):continue
            if len(openings)>=max_loops:
                report['reason']='Opening budget exceeded';return report
            shape=profile(mesh.vertices[loop],basis,tolerance)
            if 'center_2d' in shape:
                shape['center_world_mm']=(basis[:,:2]@np.array(shape.pop('center_2d'))+
                    section.normal*np.dot(section.origin,section.normal)).tolist()
            row={'id':len(openings),'support':index,'vertex_count':len(loop),'area_mm2':area(polys[li]),
                 'normal_world':section.normal.tolist(),**shape}
            report['openings'].append(row);openings.append((row,edges(loop)))
    residual=np.flatnonzero(membership<0)
    if len(residual):
        pairs=mesh.face_adjacency[np.all(membership[mesh.face_adjacency]<0,axis=1)]
        indices=np.searchsorted(residual,pairs)
        graph=coo_matrix((np.ones(len(indices)),(indices[:,0],indices[:,1])),shape=(len(residual),)*2)
        _,labels=connected_components(graph.tocsr(),directed=False)
        component=np.full(len(mesh.faces),-1,int);component[residual]=labels
        boundaries=defaultdict(set)
        for edge,faces in owners.items():
            tags={int(component[i]) for i in faces}
            for tag in tags-{-1}:
                if len(tags)>1:boundaries[tag].add(edge)
        for row,loop_edges in openings:
            adjacent={int(component[f]) for edge in loop_edges for f in owners[edge]}-{-1}
            row['wall_components']=sorted(adjacent)
        for left,(a,ae) in enumerate(openings):
            for b,be in openings[left+1:]:
                common=set(a['wall_components'])&set(b['wall_components'])
                if len(common)!=1:continue
                tag=next(iter(common))
                # Exactly these two loops must enclose the entire wall component.
                if boundaries[tag] != ae|be:continue
                n,m=np.array(a['normal_world']),np.array(b['normal_world'])
                parallel=abs(float(n@m))>1-1e-6
                report['connections'].append({'openings':[a['id'],b['id']],
                    'wall_component':tag,'wall_triangles':int(np.count_nonzero(labels==tag)),
                    'shared_boundary_verified':True,'parallel_supports':parallel,
                    'opposed_supports':bool(float(n@m)<-1+1e-6)})
    # Dominant measured planar normals supply a pose-independent axis set.
    axes=[]
    for section in sections:
        n=np.asarray(section.normal)
        if any(abs(float(n@old))>1-1e-6 for old in axes):continue
        axes.append(n)
        if len(axes)>=max_axes:break
    for n in axes:
        basis=frame(n);local=mesh.copy();local.vertices=np.asarray(mesh.vertices)@basis
        for hit in detect(local,2,tol=min(tolerance*.25,.00025)):
            center=basis[:,:2]@np.asarray(hit['center'])
            report['cylindrical_walls'].append({**hit,'axis_world':n.tolist(),
                'axis_point_world_mm':center.tolist(),'frame_to_world':basis.tolist()})
    report.update(status='measured',seconds=time.perf_counter()-started,
                  source_triangles=len(mesh.faces),source_euler=int(mesh.euler_number))
    return report
