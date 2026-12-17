"""Validated automatic surface-crossing repair using local replaceable engines.

General repair backends are tried before a geometry-recognized cyclic-ring
fallback. Original uploads and normalized imports are never overwritten.
"""
from __future__ import annotations
import hashlib,json,math,os,shutil,subprocess,time,zipfile
from pathlib import Path
import numpy as np
import trimesh
from .mesh_repair import _indexed,inspect_mesh
from .mesh_intersections import nonadjacent_crossings


def digest(path):
    with Path(path).open('rb') as source:return hashlib.file_digest(source,'sha256').hexdigest()


def cap_fold_candidate(mesh,crossings):
    """Unfold localized interior bands of a recognized cyclic-ring shell.

    No filename, dimensions, generator lookup or reference model participates.
    The outer surface, complete face connectivity
    stay fixed. Unsupported arrangements return an explicit reason.
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import breadth_first_order
    mesh=_indexed(mesh);vertices=np.asarray(mesh.vertices);faces=np.asarray(mesh.faces)
    edges=np.asarray(mesh.edges_unique);degrees=np.bincount(edges.ravel(),minlength=len(vertices))
    poles=np.flatnonzero(degrees>max(10,2*float(np.median(degrees))))
    if len(poles)!=2 or degrees[poles[0]]!=degrees[poles[1]]:raise ValueError('Not a two-pole cyclic-ring shell')
    ring_size=int(degrees[poles[0]])
    if ring_size<12 or ring_size>2048:raise ValueError('Ring size is outside the bounded recognizer')
    if not mesh.is_watertight or mesh.euler_number!=2:raise ValueError('Ring repair requires a closed genus-zero source topology')
    pole_delta=vertices[poles[1]]-vertices[poles[0]];separation=float(np.linalg.norm(pole_delta))
    if separation<=1e-8:raise ValueError('Coincident cap poles are ambiguous')
    axis=pole_delta/separation;diagonal=float(np.linalg.norm(mesh.extents))
    candidates=[]
    for outer,inner in ((int(poles[0]),int(poles[1])),(int(poles[1]),int(poles[0]))):
        direction=(vertices[inner]-vertices[outer])/separation
        neighbors=mesh.vertex_neighbors[outer];points=vertices[neighbors]-vertices[outer]
        if np.max(np.abs(points@direction))>max(1e-6,diagonal*1e-7):continue
        transverse=points-(points@direction)[:,None]*direction
        candidates.append((float(np.mean(np.linalg.norm(transverse,axis=1))),outer,inner,direction))
    if not candidates:raise ValueError('No planar exterior cap is supported by the geometry')
    _,outer,inner,axis=max(candidates,key=lambda item:item[0])
    heights=(vertices-vertices[outer])@axis;body_height=float(np.ptp(heights));floor=float(heights[inner])
    if floor<=0 or floor>.1*body_height:raise ValueError('Poles do not describe a nearby inner and outer cap')
    rows=np.r_[edges[:,0],edges[:,1]];cols=np.r_[edges[:,1],edges[:,0]]
    graph=coo_matrix((np.ones(len(rows)),(rows,cols)),shape=(len(vertices),len(vertices))).tocsr()
    order,parent=breadth_first_order(graph,inner,directed=False)
    if len(order)!=len(vertices):raise ValueError('Ring shell has disconnected geometry')
    levels=np.zeros(len(vertices),dtype=int)
    for vertex in order[1:]:levels[vertex]=levels[parent[vertex]]+1
    last=int(levels.max());counts=np.bincount(levels)
    if last<12 or counts[0]!=1 or counts[-1]!=1 or not np.all(counts[1:-1]==ring_size):raise ValueError('Source is not a complete equal-count ring stack')
    if np.any(np.ptp(levels[faces],axis=1)>1):raise ValueError('Nonlocal ring connections are unsupported')
    same=edges[levels[edges[:,0]]==levels[edges[:,1]]]
    within=np.bincount(same.ravel(),minlength=len(vertices))
    if not np.all(within[(levels>0)&(levels<last)]==2):raise ValueError('Ring cycles are incomplete')
    hit_faces=np.unique(np.asarray([hit['triangles'] for hit in crossings.get('hits',[])],dtype=int).ravel())
    if not len(hit_faces):raise ValueError('No crossing region was supplied')
    if not crossings.get('exhausted_nonadjacent_pairs'):raise ValueError('Ring repair requires a completed crossing scan')
    hit_levels=np.unique(levels[faces[hit_faces]])
    median_heights=np.array([np.median(heights[levels==level]) for level in range(last+1)])
    peak=int(np.argmax(median_heights))
    if np.max(hit_levels)>=peak-2:raise ValueError('Crossings are not confined to the interior ring wall')
    groups=np.split(hit_levels,np.flatnonzero(np.diff(hit_levels)>1)+1)
    if sum(len(group) for group in groups)>.1*last:raise ValueError('Too much of the inner wall needs reconstruction')
    basis=np.eye(3)[int(np.argmin(abs(axis)))];u=np.cross(axis,basis);u/=np.linalg.norm(u);w=np.cross(axis,u)
    xy=np.column_stack(((vertices-vertices[outer])@u,(vertices-vertices[outer])@w))
    outer_faces=faces[np.min(levels[faces],axis=1)>=peak+1]
    outer_tri=vertices[outer_faces];outer_heights=heights[outer_faces]
    neighbors=mesh.vertex_neighbors
    def cycle(level):
        ids=set(np.flatnonzero(levels==level).tolist());first=min(ids);order=[first];previous=-1;current=first
        while len(order)<len(ids):
            choices=[n for n in neighbors[current] if n in ids and n!=previous and n!=first]
            if not choices:raise ValueError('Broken ring cycle')
            nxt=min(choices);previous,current=current,nxt;order.append(nxt)
        return np.asarray(order)
    def section(height):
        active=(outer_heights.min(1)<height)&(outer_heights.max(1)>height)
        tri=outer_tri[active];z=outer_heights[active];segments=[]
        for points,hs in zip(tri,z):
            hits=[]
            for a,b in ((0,1),(1,2),(2,0)):
                if (hs[a]<=height<hs[b]) or (hs[b]<=height<hs[a]):
                    point=points[a]+(points[b]-points[a])*(height-hs[a])/(hs[b]-hs[a]);hits.append([(point-vertices[outer])@u,(point-vertices[outer])@w])
            if len(hits)==2:segments.append(hits)
        if not segments:raise ValueError('No fixed outer section bounds the repair')
        return np.asarray(segments)
    def radial(segments,direction,unique=False):
        a=segments[:,0];edge=segments[:,1]-a;den=direction[0]*edge[:,1]-direction[1]*edge[:,0];good=abs(den)>1e-12
        t=np.divide(a[:,0]*edge[:,1]-a[:,1]*edge[:,0],den,out=np.full(len(a),np.nan),where=good)
        f=np.divide(a[:,0]*direction[1]-a[:,1]*direction[0],den,out=np.full(len(a),np.nan),where=good)
        hits=t[good&(t>0)&(f>=-1e-8)&(f<=1+1e-8)]
        if not len(hits):raise ValueError('Contour is not star-shaped around the cap axis')
        if unique and np.ptp(hits)>max(1e-6,diagonal*1e-7):raise ValueError('Exterior contour is not a single radial boundary')
        return float(max(hits))
    import igl
    result=vertices.copy();regions=[]
    for group in groups:
        low=max(1,int(group.min()));high=int(group.max())
        if high-low>12:raise ValueError('Crossing band is too wide for bounded unfolding')
        if low<=2:
            low=1;anchor=max(high+1,3)
            while anchor<peak and np.min(heights[levels==anchor])<=floor+1e-5:anchor+=1
            if anchor>high+5:raise ValueError('No nearby unaffected ring bounds the cap fold')
            upper=float(np.min(heights[levels==anchor]));high=anchor-1
            for level in range(1,anchor):
                ids=np.flatnonzero(levels==level);target=floor+(upper-floor)*(level-1)/(anchor-1)
                result[ids]+=(target-heights[ids])[:,None]*axis
            regions.append({'first_ring':low,'last_ring':high,'method':'terminal_cap_unfold'})
            continue
        lower=float(np.max(heights[levels==low-1]));upper=float(np.min(heights[levels==high+1]))
        if upper<=lower or upper-lower>.1*body_height:raise ValueError('No nearby ordered rings bound the wall fold')
        distances,_,_=igl.point_mesh_squared_distance(vertices[(levels==low-1)|(levels==high+1)],vertices,outer_faces)
        clearance=float(np.median(np.sqrt(distances)))
        if clearance<=diagonal*1e-5:raise ValueError('Adjacent rings do not establish positive wall clearance')
        for level in range(low,high+1):
            ids=cycle(level);height=lower+(upper-lower)*(level-low+1)/(high-low+2)
            outer_segments=section(height);inner_segments=np.stack((xy[ids],np.roll(xy[ids],-1,axis=0)),axis=1)
            raw=np.unwrap(np.arctan2(xy[ids,1],xy[ids,0]));sign=1 if raw[-1]>raw[0] else -1
            steps=sign*np.arange(ring_size)*2*np.pi/ring_size;phase=float(np.angle(np.mean(np.exp(1j*(raw-steps)))))
            for index,theta in enumerate(phase+steps):
                direction=np.array([np.cos(theta),np.sin(theta)])
                radius=min(radial(inner_segments,direction),radial(outer_segments,direction,True)-clearance)
                if radius<=clearance:raise ValueError('No positive interior contour remains')
                point=radius*direction;result[ids[index]]=vertices[outer]+point[0]*u+point[1]*w+height*axis
        regions.append({'first_ring':low,'last_ring':high,'method':'fixed_exterior_radial_sections','measured_clearance_mm':clearance})
    movement=np.linalg.norm(result-vertices,axis=1)
    if movement.max()>.05*diagonal:raise ValueError('Corresponding vertex motion exceeds five percent of source diagonal')
    return trimesh.Trimesh(result,faces.copy(),process=False),{
        'method':'bounded_cyclic_ring_unfold','recognition':'Two cap poles, equal-count connected ring cycles and localized interior crossings',
        'ring_vertices':ring_size,'ring_layers':last-1,'regions':regions,'axis':axis.tolist(),
        'moved_vertices':int(np.count_nonzero(movement>1e-9)),
        'max_corresponding_vertex_motion_mm':float(movement.max()),'rms_corresponding_vertex_motion_mm':float(np.sqrt(np.mean(movement**2))),
        'face_connectivity_preserved':True,'outer_surface_preserved':True,
        'change_scope':'Only the crossing interior wall bands and folded cap; exterior and intact rings remain unchanged.',
        'limitation':'Recognized star-shaped cyclic-ring shells only. Interior geometry is changed and must be reviewed.'}


def _run(command, folder, timeout=120, env=None):
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    with (folder/'engine.log').open('w',encoding='utf-8') as log:
        subprocess.run(command,cwd=folder,stdout=log,stderr=subprocess.STDOUT,timeout=timeout,
                       check=True,creationflags=flags,env=env)


def windows_native_candidate(mesh,folder):
    """Use the locally owned Windows 3D-printing API; no hosted service."""
    if os.name!='nt':raise RuntimeError('Windows native repair is unavailable on this operating system')
    shell=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
    if not shell.is_file():raise RuntimeError('Windows PowerShell is unavailable')
    source=folder/'input.3mf';model=folder/'repaired.model';package=folder/'repaired.3mf'
    source.write_bytes(trimesh.exchange.threemf.export_3MF(mesh))
    helper=Path(__file__).resolve().parent/'helpers/windows_mesh_repair.ps1'
    _run([str(shell),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(helper),
          '-InputPath',str(source),'-OutputPath',str(model)],folder)
    if not model.is_file() or model.stat().st_size>250_000_000:raise ValueError('Native repair produced no bounded model part')
    with zipfile.ZipFile(source) as original,zipfile.ZipFile(package,'w',zipfile.ZIP_DEFLATED) as output:
        for member in original.infolist():
            output.writestr(member,model.read_bytes() if member.filename=='3D/3dmodel.model' else original.read(member))
    from .mesh_import import import_mesh
    candidate,_=import_mesh(package.read_bytes(),'native-repaired.3mf')
    return candidate,{'method':'windows_printing3d_repair','engine':'Windows.Graphics.Printing3D.Printing3DModel.RepairAsync',
                      'availability':'Operating-system component; unavailable or failed repairs fall through to another local backend.'}


def _blender_path():
    if os.name!='nt':return shutil.which('blender')
    base=Path(os.environ.get('ProgramFiles','C:/Program Files'))/'Blender Foundation'
    candidates=sorted(base.glob('Blender */blender.exe'),reverse=True) if base.is_dir() else []
    return str(candidates[0]) if candidates else None


def blender_candidate(mesh,folder):
    executable=_blender_path()
    if not executable:raise RuntimeError('Blender is not installed; it is an optional external local backend')
    source=folder/'input.npz';destination=folder/'repaired.npz'
    np.savez(source,vertices=mesh.vertices,faces=mesh.faces)
    helper=Path(__file__).resolve().parent/'helpers/blender_mesh_repair.py'
    environment=os.environ.copy()
    for key in ('BLENDER_USER_CONFIG','BLENDER_USER_SCRIPTS','BLENDER_USER_DATAFILES'):
        directory=folder/key.lower();directory.mkdir();environment[key]=str(directory)
    _run([executable,'--background','--factory-startup','--disable-autoexec','--python',str(helper),'--',str(source),str(destination)],folder,env=environment)
    with np.load(destination,allow_pickle=False) as data:candidate=trimesh.Trimesh(data['vertices'],data['faces'],process=False)
    return candidate,json.loads(destination.with_suffix('.json').read_text())


def _surface_samples(mesh,count=12000):
    rng=np.random.default_rng(20261212);tri=np.asarray(mesh.triangles)
    choices=rng.choice(len(tri),count,p=mesh.area_faces/mesh.area)
    uv=rng.random((count,2));uv[uv.sum(axis=1)>1]=1-uv[uv.sum(axis=1)>1]
    samples=tri[choices,0]+uv[:,0,None]*(tri[choices,1]-tri[choices,0])+uv[:,1,None]*(tri[choices,2]-tri[choices,0])
    return np.vstack((mesh.vertices,samples))


def surface_change(source,candidate,*,include_face_centers=False):
    import igl
    sites='All vertices, face centers and' if include_face_centers else 'All vertices and'
    result={'method':sites+' 12,000 deterministic area-weighted samples in each direction; sampled, not a certified maximum.'}
    for name,a,b in (('source_to_repaired',source,candidate),('repaired_to_source',candidate,source)):
        points=_surface_samples(a)
        if include_face_centers:
            points=np.vstack((points,a.triangles_center))
        distance,_,_=igl.point_mesh_squared_distance(points,np.asarray(b.vertices),np.asarray(b.faces));distance=np.sqrt(distance)
        result[name]={'max_mm':float(distance.max()),'p95_mm':float(np.quantile(distance,.95)),
                      'p99_mm':float(np.quantile(distance,.99)),'mean_mm':float(distance.mean()),'sample_count':len(points)}
    return result


def _coplanar_overlap_area(first,second):
    normal=np.cross(first[1]-first[0],first[2]-first[0]);drop=int(np.argmax(abs(normal)))
    a=np.delete(first,drop,axis=1);b=np.delete(second,drop,axis=1)
    def cross(x,y):return x[0]*y[1]-x[1]*y[0]
    orientation=1 if cross(b[1]-b[0],b[2]-b[0])>=0 else -1
    polygon=list(a)
    for i in range(3):
        edge=b[(i+1)%3]-b[i];old=polygon;polygon=[]
        if not old:break
        prior=old[-1];prior_d=orientation*cross(edge,prior-b[i])
        for point in old:
            distance=orientation*cross(edge,point-b[i])
            if (distance>=0)!=(prior_d>=0):polygon.append(prior+(point-prior)*prior_d/(prior_d-distance))
            if distance>=0:polygon.append(point)
            prior=point;prior_d=distance
    if len(polygon)<3:return 0.
    polygon=np.asarray(polygon);return abs(float(np.sum(polygon[:,0]*np.roll(polygon[:,1],-1)-polygon[:,1]*np.roll(polygon[:,0],-1))))*.5


def adjacent_crossings(mesh,max_hits=100,time_limit=45.):
    """Complete shared-simplex audit with analytic noncoplanar intersections."""
    started=time.monotonic();faces=np.asarray(mesh.faces);tri=np.asarray(mesh.triangles);vertices=np.asarray(mesh.vertices)
    tolerance=max(1e-9,float(np.linalg.norm(mesh.extents))*1e-8);chunks=[];count=0
    for incident in mesh.vertex_faces:
        ids=incident[incident>=0]
        if len(ids)<2:continue
        a,b=np.triu_indices(len(ids),1);pairs=np.sort(np.column_stack((ids[a],ids[b])),axis=1);chunks.append(pairs);count+=len(pairs)
        if count>6_000_000 or time.monotonic()-started>time_limit:
            return {'hits':[],'exhausted_shared_vertex_pairs':False,'reason':'Shared-pair resource budget exceeded','tested_pairs':0}
    pairs=np.unique(np.vstack(chunks),axis=0) if chunks else np.empty((0,2),int)
    first,second=pairs.T;fa,fb=faces[first],faces[second]
    shared=np.any(fa[:,:,None]==fb[:,None,:],axis=2);common_count=shared.sum(1)
    normals=np.asarray(mesh.face_normals);line=np.cross(normals[first],normals[second]);length=np.linalg.norm(line,axis=1)
    coplanar=length<1e-10;bad=np.zeros(len(pairs),bool)
    # Noncoplanar faces sharing an edge meet only on that edge. Shared-vertex
    # pairs meet along their plane-intersection line; compute each triangle's
    # exact interval on that line without a fragile generic predicate call.
    ids=np.flatnonzero((common_count==1)&~coplanar)
    if len(ids):
        aa=fa[ids];bb=fb[ids];shared_a=shared[ids].argmax(1);common=aa[np.arange(len(ids)),shared_a]
        shared_b=(bb==common[:,None]).argmax(1);direction=line[ids]/length[ids,None];origin=vertices[common]
        def intervals(face,index):
            e1=vertices[face[np.arange(len(ids)),(index+1)%3]]-origin;e2=vertices[face[np.arange(len(ids)),(index+2)%3]]-origin
            g11=np.einsum('ij,ij->i',e1,e1);g22=np.einsum('ij,ij->i',e2,e2);g12=np.einsum('ij,ij->i',e1,e2)
            d1=np.einsum('ij,ij->i',e1,direction);d2=np.einsum('ij,ij->i',e2,direction);den=g11*g22-g12*g12
            c1=(d1*g22-d2*g12)/den;c2=(d2*g11-d1*g12)/den
            positive=(c1>=-1e-10)&(c2>=-1e-10)&((c1+c2)>0);negative=(c1<=1e-10)&(c2<=1e-10)&((c1+c2)<0)
            pos=np.divide(1.,c1+c2,out=np.zeros(len(ids)),where=positive);neg=np.divide(-1.,c1+c2,out=np.zeros(len(ids)),where=negative)
            return pos,neg
        ap,an=intervals(aa,shared_a);bp,bn=intervals(bb,shared_b)
        bad[ids]=(np.minimum(ap,bp)>tolerance)|(np.minimum(an,bn)>tolerance)
    complete=True
    for index in np.flatnonzero(coplanar):
        if time.monotonic()-started>time_limit:complete=False;break
        bad[index]=_coplanar_overlap_area(tri[first[index]],tri[second[index]])>tolerance*tolerance
    hit_ids=np.flatnonzero(bad)
    return {'hits':[{'triangles':pairs[i].tolist(),'coplanar':bool(coplanar[i])} for i in hit_ids[:max_hits]],
            'exhausted_shared_vertex_pairs':complete,'hit_count':len(hit_ids),'tested_pairs':len(pairs),'seconds':time.monotonic()-started,
            'coordinate_tolerance_mm':tolerance,'limitations':['Floating-point plane intervals and coplanar clipping; not an exact arithmetic certificate.']}


def boundary_retention(source,candidate,allowed_changed_faces=None):
    """Retain exposed material boundaries, including isolated parts and cavities.

    A union may discard buried faces. Opposite-side winding probes distinguish
    those from source surfaces bordering air. Every source face is probed.
    """
    import igl
    diagonal=float(np.linalg.norm(source.extents));epsilon=max(1e-7,diagonal*1e-6)
    tolerance=max(.001,diagonal*1e-4)
    points=np.asarray(source.triangles_center);normal=np.asarray(source.face_normals)
    plus=igl.fast_winding_number(np.asarray(source.vertices),np.asarray(source.faces),points+normal*epsilon)
    minus=igl.fast_winding_number(np.asarray(source.vertices),np.asarray(source.faces),points-normal*epsilon)
    exposed=(abs(plus)<.25)&(minus>.75)
    allowed=np.zeros(len(source.faces),bool)
    if allowed_changed_faces is not None:allowed[np.asarray(allowed_changed_faces,dtype=int)]=True
    protected=exposed&~allowed
    if np.any(protected):
        distance,_,_=igl.point_mesh_squared_distance(points[protected],np.asarray(candidate.vertices),np.asarray(candidate.faces));maximum=float(np.sqrt(distance).max())
    else:maximum=0.
    bounds=float(np.max(abs(source.bounds-candidate.bounds)))
    return {'passed':bool(maximum<=tolerance and bounds<=tolerance),'protected_faces':int(protected.sum()),
            'exposed_source_faces':int(exposed.sum()),'explicitly_changed_faces':int(allowed.sum()),
            'max_protected_face_center_deviation_mm':maximum,'bounds_change_max_mm':bounds,'tolerance_mm':tolerance,
            'method':'Every source face center, two-sided generalized winding probes, and original bounds; buried union faces may disappear.',
            'limitations':['Fast winding classification and face-center distances are sampled numerical evidence, not exact material equivalence.']}

def stock_surface_retention(source, candidate, change, *, rounded=False):
    """Qualify topology-preserving resampling of measured analytic stock."""
    target = .1
    maximum_limit = min(3.5 * target, .02 * float(np.linalg.norm(source.extents)))
    bounds_shift = float(np.max(abs(source.bounds - candidate.bounds)))
    same_through_topology = (
        source.is_volume and candidate.is_volume and source.body_count == candidate.body_count == 1
        and source.euler_number == candidate.euler_number == (2 if rounded else 0)
    )
    volume_change = abs(float(candidate.volume - source.volume)) / max(abs(float(source.volume)), 1e-15)
    fits = [change[name] for name in ('source_to_repaired', 'repaired_to_source')]
    fits_surface = all(fit['max_mm'] <= maximum_limit and fit['p95_mm'] <= target for fit in fits)
    return {
        'passed': bool(same_through_topology and fits_surface and bounds_shift <= maximum_limit
                       and volume_change <= .01),
        'method': ('Bounded full-surface resampling of a source-supported round protrusion' if rounded else 'Bounded full-surface resampling of one source-supported countersunk through-hole'),
        'single_body_topology_preserved': bool(same_through_topology),
        **({} if rounded else {'single_through_topology_preserved': bool(same_through_topology)}),
        'max_sampled_surface_shift_limit_mm': maximum_limit,
        'p95_sampled_surface_shift_limit_mm': target,
        'bounds_change_max_mm': bounds_shift,
        'relative_volume_change': volume_change,
        'relative_volume_change_limit': .01,
    }


def validate_candidate(source,candidate_path,method,allowed_changed_faces=None):
    candidate=_indexed(trimesh.load(str(candidate_path),force='mesh',process=False))
    if not len(candidate.faces) or len(candidate.faces)>500000 or not np.isfinite(candidate.vertices).all():
        return {'accepted':False,'reason':'Candidate exceeds finite geometry limits'}
    health=inspect_mesh(candidate);report={'accepted':False,'health':health}
    if not health['watertight'] or health['closed_components']!=health['components']:
        report['reason']='Candidate does not have closed, consistently oriented manifold topology';return report
    from .mesh_repair import _parts,_nesting
    parts=_parts(candidate);depths=_nesting(parts)
    if depths is None or any(depth is None or part.volume==0 or ((part.volume<0)!=(depth%2==1)) for (_,part),depth in zip(parts,depths)):
        report['reason']='Candidate shell orientation or cavity nesting is ambiguous';return report
    report['closed_shell_nesting_depths']=depths
    crossings=nonadjacent_crossings(candidate,max_hits=20000);report['crossing_audit']=crossings
    if crossings['hits'] or not crossings['exhausted_nonadjacent_pairs']:
        report['reason']='Candidate retains crossings or the nonadjacent scan is incomplete';return report
    adjacent=adjacent_crossings(candidate);report['adjacent_crossing_audit']=adjacent
    if adjacent['hits'] or not adjacent['exhausted_shared_vertex_pairs']:
        report['reason']='Candidate has overlapping adjacent triangles or the shared-vertex scan is incomplete';return report
    if method in ('stock_surface', 'rounded_stock_surface'):
        change=surface_change(source,candidate,include_face_centers=True)
        retention=stock_surface_retention(source,candidate,change,rounded=method=='rounded_stock_surface')
        report['boundary_retention']=retention
        report['surface_change']=change
        if not retention['passed']:
            report['reason']='Stock resampling failed single-body topology or bounded bidirectional surface retention';return report
    else:
        retention=boundary_retention(source,candidate,allowed_changed_faces);report['boundary_retention']=retention
        if not retention['passed']:
            report['reason']='Candidate removes or moves an unaffected exterior or cavity boundary';return report
        change=surface_change(source,candidate);report['surface_change']=change
    limit=max(.05,float(np.linalg.norm(source.extents))*.02)
    report['new_surface_deviation_limit_mm']=limit
    if change['repaired_to_source']['max_mm']>limit or (method=='cyclic_ring' and change['source_to_repaired']['max_mm']>limit):
        report['reason']='Candidate exceeds the bounded surface-change limit';return report
    report.update(accepted=True,reason='Closed manifold candidate passed complete nonadjacent and shared-vertex scans and bounded sampled shape checks.',
                  repaired_sha256=digest(candidate_path),source_volume_mm3=float(source.volume),repaired_volume_mm3=float(candidate.volume),
                  volume_change_mm3=float(candidate.volume-source.volume),bounds_change_max_mm=float(np.max(abs(candidate.bounds-source.bounds))))
    return report


def repair_crossings(source_path,output_path,report_path,progress=None,backends=None):
    """Try generic local engines first, then a bounded recognized-family fallback.

    A rejected engine result never replaces the working mesh. The successful
    result is reloaded from STL and audited before the caller can adopt it.
    """
    from converter_app.atomic_json import write_json_atomic
    source_path=Path(source_path).resolve();output_path=Path(output_path).resolve();report_path=Path(report_path).resolve()
    if source_path==output_path:raise ValueError('Crossing repair requires a distinct output path')
    before=digest(source_path);mesh=_indexed(trimesh.load(str(source_path),force='mesh',process=False));started=time.monotonic()
    report={'status':'unresolved','changed':False,'source_sha256':before,'original_immutable':True,'attempts':[],
            'representation':'Mesh repair; not CAD reconstruction or manufacturing certification.'}
    if len(mesh.faces)>500000:
        report.update(status='not_checked',message='Automatic crossing repair supports at most 500,000 triangles.')
    else:
        if progress:progress('repair_crossings','Checking all source surface-crossing pairs')
        initial=nonadjacent_crossings(mesh,max_hits=20000);report['source_crossing_audit']=initial
        source_adjacent=None
        if not initial['hits'] and initial['exhausted_nonadjacent_pairs']:
            source_adjacent=adjacent_crossings(mesh);report['source_adjacent_crossing_audit']=source_adjacent
        initial_hits=initial['hits']+list((source_adjacent or {}).get('hits',[]))
        if not initial_hits:
            complete=initial['exhausted_nonadjacent_pairs'] and bool((source_adjacent or {}).get('exhausted_shared_vertex_pairs'))
            report.update(status='not_needed' if complete else 'unresolved',message='No surface crossings detected; no crossing repair was performed.' if complete else 'Surface-crossing checks are incomplete; conversion remains blocked.')
        else:
            engines=backends if backends is not None else ('windows_native','blender_exact','cyclic_ring','bounded_local','stock_surface','rounded_stock_surface')
            root=report_path.parent/'crossing-attempts';root.mkdir(exist_ok=True)
            import uuid
            for name in engines:
                folder=root/(name+'-'+uuid.uuid4().hex[:8]);folder.mkdir();attempt={'backend':name};tick=time.monotonic()
                try:
                    if progress:progress('repair_crossings','Repairing surface crossings with '+name.replace('_',' '))
                    if name=='windows_native':candidate,evidence=windows_native_candidate(mesh,folder)
                    elif name=='blender_exact':candidate,evidence=blender_candidate(mesh,folder)
                    elif name=='cyclic_ring':
                        candidate,evidence=cap_fold_candidate(mesh,{**initial,'hits':initial_hits})
                        try:
                            from .contact_relaxation import restore_source_geometry
                            candidate,restoration=restore_source_geometry(mesh,candidate);evidence['source_restoration']=restoration
                            motion=np.linalg.norm(candidate.vertices-mesh.vertices,axis=1)
                            evidence['proposal_max_corresponding_vertex_motion_mm']=evidence['max_corresponding_vertex_motion_mm']
                            evidence.update(max_corresponding_vertex_motion_mm=float(motion.max()),rms_corresponding_vertex_motion_mm=float(np.sqrt(np.mean(motion**2))),moved_vertices=int(np.count_nonzero(motion>1e-9)))
                        except ImportError:pass
                    elif name == 'bounded_local':
                        from .crossing_repair import relax_crossings
                        if mesh.body_count != 1 or not initial['exhausted_nonadjacent_pairs']:
                            raise ValueError('Local relaxation needs one connected mesh and a complete crossing scan')
                        trial = folder/'relaxed.stl'
                        result = relax_crossings(source_path, {**initial, 'hits':initial_hits}, trial,
                                                 folder/'relaxation-check.json', progress)
                        if result is None:
                            raise ValueError('Bounded local relaxation could not clear the crossings')
                        _, _, evidence = result
                        candidate = _indexed(trimesh.load(str(trial), force='mesh', process=False))
                    elif name == 'stock_surface':
                        from .stock_surface_repair import repair_candidate
                        candidate,evidence=repair_candidate(mesh,tolerance=.1)
                        if candidate is None:
                            attempt['engine']=evidence
                            raise ValueError(evidence.get('reason','No supported countersunk stock repair'))
                    elif name == 'rounded_stock_surface':
                        from .rounded_stock_repair import repair_candidate
                        candidate,evidence=repair_candidate(mesh,folder,tolerance=.1)
                        if candidate is None:
                            attempt['engine']=evidence
                            raise ValueError(evidence.get('reason','No supported rounded stock repair'))
                    else:raise ValueError('Unknown crossing-repair backend')
                    attempt['engine']=evidence;path=folder/'candidate.stl';candidate.export(path)
                    allowed=None
                    if name=='cyclic_ring' and np.array_equal(candidate.faces,mesh.faces):
                        moved=np.linalg.norm(candidate.vertices-mesh.vertices,axis=1)>1e-8
                        allowed=np.flatnonzero(np.any(moved[mesh.faces],axis=1))
                    if name == 'bounded_local':
                        # The local solver retains triangle order. Compare physical
                        # corners, as exact welding may renumber vertices after motion.
                        if candidate.faces.shape != mesh.faces.shape:
                            raise ValueError('Local repair changed triangle count')
                        changed = np.max(np.abs(mesh.triangles - candidate.triangles), axis=(1,2)) > 1e-8
                        allowed = np.flatnonzero(changed)
                    validation=validate_candidate(mesh,path,name,allowed);attempt['validation']=validation
                    if validation['accepted']:
                        if digest(source_path)!=before:raise RuntimeError('Crossing-repair source changed during processing')
                        if output_path.exists():raise ValueError('Validated crossing output already exists')
                        shutil.copyfile(path,output_path)
                        report.update(status='ready',changed=digest(output_path)!=before,backend=name,repaired_sha256=digest(output_path),
                                      validation=validation,engine=evidence,message='Surface crossings repaired on a separate working mesh; original upload preserved.')
                except (Exception,) as error:
                    attempt['error']=str(error);attempt['accepted']=False
                attempt['seconds']=time.monotonic()-tick;report['attempts'].append(attempt)
                if report['status']=='ready':break
            if report['status']!='ready':report['message']='Automatic repair did not produce a validated closed mesh. Crossings remain; the original is preserved.'
    if digest(source_path)!=before:raise RuntimeError('Crossing-repair source changed during processing')
    report['seconds']=time.monotonic()-started;write_json_atomic(report_path,report);return report
