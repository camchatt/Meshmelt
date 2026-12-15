"""Detect inward cylindrical walls even if their exit crosses a fillet.

Inputs are oriented welded triangles in a millimetre part frame. A wall is
evidence, never authority to cut. Clearance is tested on the original mesh.
The construction route must still qualify its whole reconstructed solid.
"""
import numpy as np
from scipy.sparse import coo_matrix
from mesh2cad.fit import _circle2d


def _dot(a,b):
    return np.einsum('...i,...i->...',a,b)


def _cross(a,b):
    return a[...,0]*b[...,1]-a[...,1]*b[...,0]


def _seeds(p,faces,tol):
    """Vote from two projected chords at a vertex. Avoid a global circle search."""
    i,j=faces.ravel(),np.roll(faces,-1,axis=1).ravel()
    i,j=np.r_[i,j],np.r_[j,i]
    graph=coo_matrix((np.ones(len(i)),(i,j)),shape=(len(p),)*2).tocsr()
    deg=np.diff(graph.indptr)
    triples=[]
    for n in np.unique(deg):
        if n<2 or n>40:
            continue
        rows=np.flatnonzero(deg==n)
        near=graph.indices[graph.indptr[rows,None]+np.arange(n)]
        a,b=np.triu_indices(n,1)
        triples.append(np.column_stack((np.repeat(rows,len(a)),near[:,a].ravel(),near[:,b].ravel())))
    if not triples:
        return
    i,j,k=np.vstack(triples).T
    a,b=p[j]-p[i],p[k]-p[i]
    aa,bb,den=_dot(a,a),_dot(b,b),2*_cross(a,b)
    ok=(_dot(a,b)<0)&(np.minimum(aa,bb)>(5*tol)**2)&(abs(den)>.01*np.sqrt(aa*bb))
    if not ok.any():
        return
    offset=((aa[ok,None]*b[ok]-bb[ok,None]*a[ok])[:,::-1]*[1,-1])/den[ok,None]
    circles=np.c_[p[i[ok]]+offset,np.linalg.norm(offset,axis=1)]
    groups,idx,key=np.unique(np.round(circles/(3*tol)),axis=0,return_index=True,return_inverse=True)
    key=key.ravel()
    bins=np.floor(8*np.arctan2(offset[:,1],offset[:,0])/np.pi).astype(int)%16
    angles=np.bincount(np.unique(16*key+bins)//16,minlength=len(groups))
    votes=np.bincount(key)
    for j in np.argsort(-votes):
        if angles[j]>=3 and circles[idx[j],2]>20*tol:
            yield circles[idx[j]]


def _clearance(tri,center,r):
    # Check the entire projection, including caps and off-centre obstructions.
    near=tri[np.all((tri.min(1)<=center+r)&(tri.max(1)>=center-r),axis=1)]-center
    if not len(near):
        return 0.,0.
    v=np.linalg.norm(near,axis=2).min()
    d=np.roll(near,-1,axis=1)-near
    side=_cross(near,d)
    if ((side.min(1)>1.e-14)|(side.max(1)<-1.e-14)).any():
        return float(v),0.
    u=np.clip(-_dot(near,d)/np.maximum(_dot(d,d),1.e-30),0.,1.)
    return float(v),float(np.linalg.norm(near+u[:,:,None]*d,axis=2).min())


def _coverage(tri,c):
    # A sorted list of all wall vertices can hide a missing sector.
    a=np.arctan2(tri[:,:,1]-c[1],tri[:,:,0]-c[0])
    a=a[:,:1]+(a-a[:,:1]+np.pi)%(2*np.pi)-np.pi
    spans=np.c_[a.min(1),a.max(1)]
    width=float(np.ptp(spans,axis=1).max())
    arcs=np.vstack((spans-2*np.pi,spans,spans+2*np.pi))
    end=-np.pi
    for lo,hi in arcs[arcs[:,0].argsort()]:
        if lo>end+1.e-7:
            break
        end=max(end,hi)
    return end>=np.pi-1.e-7,width


def detect(mesh,axis=2,tol=.00025):
    """Return wall measurements. Only through=True can propose a full-length cut."""
    if axis not in (0,1,2) or not 0<tol<.1:
        raise ValueError('Expected a part axis and positive submillimetre tolerance')
    if not mesh.is_volume or mesh.body_count!=1:
        return []
    p=np.delete(np.asarray(mesh.vertices),axis,axis=1)
    normal=np.asarray(mesh.face_normals)
    mask=abs(normal[:,axis])<.177
    faces=np.asarray(mesh.faces)[mask]
    norms=np.delete(normal[mask],axis,axis=1)
    tri=p[np.asarray(mesh.faces)]
    result=[]
    def duplicate(c,r):
        return any(np.linalg.norm(c-q['center'])<3*tol and abs(r-q['radius'])<3*tol for q in result)
    for number,seed in enumerate(_seeds(p,faces,tol)):
        if number>=256:
            return []  # Ambiguous stock. Leave existing routes in control.
        c,r=seed[:2],seed[2]
        if duplicate(c,r):
            continue
        for band in [2*tol,tol,tol]:
            near=abs(np.hypot(*(p-c).T)-r)<=band
            keep=near[faces].all(1)
            part=faces[keep]
            supported=part[_dot(norms[keep],c-p[part[:,0]])>.84*r]
            ids=np.unique(supported)
            if len(ids)<9 or len(supported)<8:
                break
            x,y,r=_circle2d(*(p[ids]-c).T)
            c=c+[x,y]
        else:
            if duplicate(c,r):
                continue
            err=abs(np.linalg.norm(p[ids]-c,axis=1)-r).max()
            height=np.asarray(mesh.vertices)[ids,axis]
            if err>tol or np.ptp(height)<50*tol:
                continue
            full,width=_coverage(p[supported],c)
            if not full or width>np.pi/4:
                continue
            v,gap=_clearance(tri,c,r)
            # Allow chordal sag only to the extent observed on this wall.
            core=r*max(.975,np.cos(width/2))-2*tol
            result.append(dict(axis=axis,center=c.tolist(),radius=float(r),
                               wall_vertices=len(ids),wall_triangles=len(supported),
                               wall_range_mm=[float(height.min()),float(height.max())],
                               radial_error_mm=float(err),clearance_mm=gap,
                               min_vertex_radius_mm=v,core_mm=float(core),
                               through=bool(v>=r-tol and gap>=core)))
    return result


def through_bores(mesh,count):
    """A simple stock proposal needs a complete set of parallel through bores."""
    for axis in range(3):
        hits=[q for q in detect(mesh,axis) if q['through']]
        if len(hits)==count:
            return hits
    return []
