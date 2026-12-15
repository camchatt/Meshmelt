"""Local source-transition charts with unchanged surrounding fair geometry."""
import numpy as np
from scipy import sparse
from .fair_regions import _basis,_product,derivative_gram,bounded_fair_solve
from .semantic_rims import _surface_arrays,_occ


def chart_coordinates(surface,points,arrays=None):
    """Invert the admitted physical-X, transverse-linear-Y graph chart."""
    p,ku,kv=_surface_arrays(surface) if arrays is None else arrays;points=np.asarray(points);x=points[:,0]
    edges=_basis(x,ku,3)@p[:,[0,-1],1]
    v=(points[:,1]-edges[:,0])/(edges[:,1]-edges[:,0])
    return np.c_[x,v]


def graph_height_metric(surface,points,arrays=None):
    """Linearized height-to-normal scale; final nearest-distance QA is authoritative."""
    p,ku,kv=_surface_arrays(surface) if arrays is None else arrays;uv=chart_coordinates(surface,points,(p,ku,kv));bu=_basis(uv[:,0],ku,3);bv=_basis(uv[:,1],kv,3);dx=_product(_basis(uv[:,0],ku,3,1),bv);dv=_product(bu,_basis(uv[:,1],kv,3,1));width=(bu@p[:,[0,-1],1]);zy=(dv@p[:,:,2].ravel())/(width[:,1]-width[:,0]);zx=dx@p[:,:,2].ravel()-zy*(dx@p[:,:,1].ravel());return np.sqrt(1+zx*zx+zy*zy)


def fit_local_transition(surface,points,bounds,spacing,envelope=.09,fairness=1.,refinement_bounds=None):
    """Refine one local chart; keep its boundary and first derivatives exact.

    Bounds are source-derived UV coordinates. No global knots or coefficients
    change. Both fixed boundary jets contribute to the physical fairness energy.
    A returned unconverged report is not an accuracy certificate.
    """
    u0,u1,v0,v1=map(float,bounds);patch=surface.Copy();patch.Segment(u0,u1,v0,v1)
    ru0,ru1,rv0,rv1=(u0,u1,v0,v1) if refinement_bounds is None else refinement_bounds
    for x in np.arange(max(u0,ru0)+spacing[0],min(u1,ru1)-spacing[0]*.1,spacing[0]):patch.InsertUKnot(float(x),1,1e-10,False)
    for v in np.arange(max(v0,rv0)+spacing[1],min(v1,rv1)-spacing[1]*.1,spacing[1]):patch.InsertVKnot(float(v),1,1e-10,False)
    poles,ku,kv=_surface_arrays(patch);nu,nv=poles.shape[:2];points=np.asarray(points);points=points[(points[:,0]>=u0)&(points[:,0]<=u1)];uv=chart_coordinates(surface,points);mask=(uv[:,0]>=u0)&(uv[:,0]<=u1)&(uv[:,1]>=v0)&(uv[:,1]<=v1);uv=uv[mask];points=np.asarray(points)[mask]
    design=_product(_basis(uv[:,0],ku,3),_basis(uv[:,1],kv,3));fixed=np.ones((nu,nv),bool);fixed[2:-2,2:-2]=False;free=np.flatnonzero(~fixed.ravel());known=np.flatnonzero(fixed.ravel());base=poles[:,:,2].ravel()
    width=(surface.Value((u0+u1)/2,v1).Y()-surface.Value((u0+u1)/2,v0).Y())/(v1-v0)
    gu={d:derivative_gram(ku,3,d) for d in range(4)};gv={d:derivative_gram(kv,3,d) for d in range(4)};penalty=sparse.csc_matrix((nu*nv,nu*nv))
    for du,dv,weight in [(2,0,.1),(0,2,.1),(1,1,.2),(3,0,50.),(0,3,1.)]:penalty+=sparse.kron(gu[du],gv[dv],format='csc')*(weight*fairness/(u1-u0)/width**(2*dv))
    metric=graph_height_metric(surface,points);fit_envelope=envelope*metric
    result,report=bounded_fair_solve(design[:,free],points[:,2]-design[:,known]@base[known],penalty[free][:,free],fit_envelope,linear_term=penalty[free][:,known]@base[known],iterations=4000)
    values=base.copy();values[free]=result;poles[:,:,2]=values.reshape(nu,nv);patch=_occ(poles,ku,kv)
    error=design@values-points[:,2];report.update({'bounds_uv':[u0,u1,v0,v1],'poles':[nu,nv],'sample_count':len(points),'maximum_height_residual_mm':float(np.max(abs(error))),'maximum_linearized_normal_residual_mm':float(np.max(abs(error)/metric)),'boundary_continuity':'C1 exact shared outer two control rows and columns','global_coefficients_changed':False,'worst_samples':[{'point':points[i].tolist(),'uv':uv[i].tolist(),'residual_mm':float(error[i])} for i in np.argsort(abs(error))[-8:]]})
    return patch,report


def replace_local_chart(surface,patch):
    """Partition an original rectangular support around one replacement chart."""
    a,b,c,d=surface.Bounds();u0,u1,v0,v1=patch.Bounds();parts=[]
    for bounds in [(a,u0,c,d),(u1,b,c,d),(u0,u1,c,v0),(u0,u1,v1,d)]:
        x0,x1,y0,y1=bounds
        if x1-x0>1e-10 and y1-y0>1e-10:
            piece=surface.Copy();piece.Segment(*map(float,bounds));parts.append(piece)
    return parts+[patch]


def detect_transition_regions(mesh,surface,target):
    """Connected steep source faces needing more local graph freedom.

    This shares the mechanical-wall normal/adjacency evidence used by the
    underside feature detector. Only faces close to the admitted outer cap are
    eligible; the final whole-mesh validation still retains every source face.
    """
    from scipy.sparse.csgraph import connected_components
    p,ku,kv=_surface_arrays(surface);centers=mesh.triangles_center;n=mesh.face_normals
    ids=np.flatnonzero((n[:,2]>.1)&(n[:,2]<.65)&(abs(n[:,0])>.6)&(centers[:,0]>ku[0])&(centers[:,0]<ku[-1]))
    uv=chart_coordinates(surface,centers[ids],(p,ku,kv));ok=(uv[:,1]>0)&(uv[:,1]<1);ids=ids[ok];uv=uv[ok]
    a=_product(_basis(uv[:,0],ku,3),_basis(uv[:,1],kv,3));error=a@p[:,:,2].ravel()-centers[ids,2];ids=ids[abs(error)<5*target]
    mask=np.zeros(len(n),bool);mask[ids]=True;adj=mesh.face_adjacency;adj=adj[mask[adj].all(1)]
    _,labels=connected_components(sparse.coo_matrix((np.ones(len(adj)),(adj[:,0],adj[:,1])),shape=(len(n),len(n))),directed=False);records=[]
    for label in np.unique(labels[ids]):
        fs=ids[labels[ids]==label];points=mesh.vertices[np.unique(mesh.faces[fs])];lo=points.min(0);hi=points.max(0)
        if hi[2]-lo[2]<target*1.5 or mesh.area_faces[fs].sum()<target*target*2:continue
        uv=chart_coordinates(surface,points,(p,ku,kv))
        if np.min(uv[:,1])<=0 or np.max(uv[:,1])>=1:continue
        a=_product(_basis(uv[:,0],ku,3),_basis(uv[:,1],kv,3));error=a@p[:,:,2].ravel()-points[:,2];maximum=float(np.max(abs(error)/graph_height_metric(surface,points,(p,ku,kv))))
        if maximum<target:continue
        records.append({'bounds_mm':[lo.tolist(),hi.tolist()],'source_face_ids':fs.tolist(),'source_triangles':len(fs),'source_height_change_mm':float(hi[2]-lo[2]),'background_max_height_error_mm':maximum,'normal_evidence':'connected upward-facing steep longitudinal source triangles'})
    return sorted(records,key=lambda r:r['background_max_height_error_mm'],reverse=True)


def sample_outer_graph(mesh,surface,bounds,counts=(101,65),offset=(0.,0.)):
    """Fresh vertical source intersections on a local admitted roof chart."""
    u0,u1,v0,v1=bounds;xs=np.linspace(u0,u1,counts[0]);vs=np.linspace(v0,v1,counts[1]);xs=xs[1:-1]+offset[0]*(xs[1]-xs[0]);vs=vs[1:-1]+offset[1]*(vs[1]-vs[0]);rows=[]
    for x in xs:
        section=mesh.section([1,0,0],[float(x),0,0])
        if section is None:raise ValueError('Local source chart section is missing')
        aa=np.vstack([p[:-1] for p in section.discrete]);bb=np.vstack([p[1:] for p in section.discrete])
        for v in vs:
            y=surface.Value(float(x),float(v)).Y();mask=((aa[:,1]-y)*(bb[:,1]-y)<=0)&(abs(bb[:,1]-aa[:,1])>1e-12);z=aa[mask,2]+(y-aa[mask,1])/(bb[mask,1]-aa[mask,1])*(bb[mask,2]-aa[mask,2])
            if len(z)<2:raise ValueError('Local source ray leaves material footprint')
            rows.append([x,y,max(z)])
    return np.asarray(rows)


def expand_transition_region(mesh,surface,evidence,target):
    """Include the connected source deviation surrounding a sharp transition.

    A chart cannot meet an already-inaccurate background at its boundary. Grow
    through adjacent outer-cap faces until the source is close to that background.
    """
    p,ku,kv=_surface_arrays(surface);vertices=mesh.vertices;valid=(vertices[:,0]>ku[0])&(vertices[:,0]<ku[-1]);ids=np.flatnonzero(valid);uv=chart_coordinates(surface,vertices[ids],(p,ku,kv));inside=(uv[:,1]>0)&(uv[:,1]<1);valid[:]=False;ids=ids[inside];uv=uv[inside];valid[ids]=True
    difference=np.zeros(len(vertices));a=_product(_basis(uv[:,0],ku,3),_basis(uv[:,1],kv,3));difference[ids]=(a@p[:,:,2].ravel()-vertices[ids,2])/graph_height_metric(surface,vertices[ids],(p,ku,kv));error=np.max(abs(difference[mesh.faces]),axis=1)
    eligible=valid[mesh.faces].all(1)&(mesh.face_normals[:,2]>.1)&(error>target*.95)&(error<target*5)
    adj=mesh.face_adjacency;adj=adj[eligible[adj].all(1)];from scipy.sparse.csgraph import connected_components
    _,labels=connected_components(sparse.coo_matrix((np.ones(len(adj)),(adj[:,0],adj[:,1])),shape=(len(mesh.faces),len(mesh.faces))),directed=False);seed=np.array(evidence['source_face_ids']);chosen=eligible&np.isin(labels,labels[seed[eligible[seed]]]);fs=np.unique(np.r_[np.flatnonzero(chosen),seed]);v=vertices[np.unique(mesh.faces[fs])];result=dict(evidence);result['bounds_mm']=[v.min(0).tolist(),v.max(0).tolist()];result['expanded_source_face_ids']=fs.tolist();return result
