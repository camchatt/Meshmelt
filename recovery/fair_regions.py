"""Fair physical graph regions with explicit geometry-derived crease knots."""
from dataclasses import dataclass
import numpy as np
from scipy import sparse
from scipy.interpolate import BSpline
from scipy.sparse.linalg import spsolve, factorized


def _basis(values,knots,degree,derivative=0):
    n=len(knots)-degree-1
    if derivative==0:return BSpline.design_matrix(values,knots,degree).tocsr()
    return sparse.csr_matrix(BSpline(knots,np.eye(n),degree)(values,nu=derivative))


def _product(a,b):
    rows=[];cols=[];data=[]
    for i in range(a.shape[0]):
        aa,ab=a.indptr[i:i+2];ba,bb=b.indptr[i:i+2]
        rows.extend([i]*((ab-aa)*(bb-ba)));cols.extend((a.indices[aa:ab,None]*b.shape[1]+b.indices[None,ba:bb]).ravel());data.extend((a.data[aa:ab,None]*b.data[None,ba:bb]).ravel())
    return sparse.csr_matrix((data,(rows,cols)),shape=(a.shape[0],a.shape[1]*b.shape[1]))


def _knots(lo,hi,creases,spacing):
    bounds=[lo]+list(creases)+[hi];out=[lo]*4
    for i,(a,b) in enumerate(zip(bounds[:-1],bounds[1:])):
        intervals=max(1,int(np.ceil((b-a)/spacing)));out.extend(np.linspace(a,b,intervals+1)[1:-1]);out.extend([b]*(4 if i==len(bounds)-2 else 2))
    return np.asarray(out,float)


@dataclass
class RegionGraph:
    z:np.ndarray
    ku:np.ndarray
    kv:np.ndarray
    xbreaks:list
    ybreaks:list

    @property
    def bounds(self):return np.array([[self.ku[0],self.kv[0]],[self.ku[-1],self.kv[-1]]])
    def design(self,xy,du=0,dv=0):return _product(_basis(xy[:,0],self.ku,3,du),_basis(xy[:,1],self.kv,3,dv))
    def evaluate(self,xy):
        xy=np.asarray(xy);return np.column_stack([xy,self.design(xy)@self.z.ravel()])
    def to_occ(self):
        from mesh2cad.freeform import BSplineSurf,to_occ
        x=np.array([np.mean(self.ku[i+1:i+4]) for i in range(self.z.shape[0])]);y=np.array([np.mean(self.kv[i+1:i+4]) for i in range(self.z.shape[1])]);xx,yy=np.meshgrid(x,y,indexing='ij');return to_occ(BSplineSurf(np.stack([xx,yy,self.z],axis=-1),self.ku,self.kv,3))
    def fairness(self):
        rows=[]
        for xa,xb in zip(self.xbreaks[:-1],self.xbreaks[1:]):
            for ya,yb in zip(self.ybreaks[:-1],self.ybreaks[1:]):
                x=np.linspace(xa,xb,101)[1:-1];y=np.linspace(ya,yb,21)[1:-1];xx,yy=np.meshgrid(x,y,indexing='ij');xy=np.c_[xx.ravel(),yy.ravel()];r={'bounds_mm':[[xa,ya],[xb,yb]]}
                for du,dv in [(2,0),(1,1),(0,2),(3,0),(0,3)]:
                    d=self.design(xy,du,dv)@self.z.ravel();r[f'd{du}{dv}_rms']=float(np.sqrt(np.mean(d*d)));r[f'd{du}{dv}_p99']=float(np.quantile(abs(d),.99))
                rows.append(r)
        return rows



def derivative_gram(knots,degree,derivative,weight_function=None):
    """Exactly integrate squared spline derivatives using Gauss quadrature.

    A single midpoint per span underintegrates cubic tensor products and leaves
    oscillating transverse modes nearly unpenalized. Four Gauss points integrate
    degree-six products exactly on every nonzero cubic span.
    """
    nodes,weights=np.polynomial.legendre.leggauss(degree+1)
    breaks=np.unique(knots);width=np.diff(breaks)
    x=((breaks[:-1]+breaks[1:])[:,None]/2+width[:,None]*nodes/2).ravel()
    w=(width[:,None]*weights/2).ravel()
    if weight_function is not None:w*=np.asarray(weight_function(x),float)
    d=_basis(x,knots,degree,derivative)
    return (d.T@sparse.diags(w)@d).tocsc()


def bounded_fair_solve(design, values, penalty, bound, iterations=1800,linear_term=None,coefficient_lower=None,coefficient_upper=None):
    """Minimize bending within a sampled residual envelope using sparse ADMM.

    The fixed sparse factorization is reused. Bounds constrain fitting samples,
    not whole-surface deviation; downstream independent CAD validation remains
    authoritative. An infeasible/unconverged envelope is explicitly reported.
    """
    a=design.tocsr();values=np.asarray(values,float);n=len(values)
    if penalty.shape!=(a.shape[1],a.shape[1]) or not np.isfinite(a.data).all() or not np.isfinite(penalty.data).all():raise ValueError('Finite compatible fit matrices required')
    if values.ndim!=1 or n!=a.shape[0] or not np.isfinite(values).all() or not np.isfinite(bound).all() or np.any(np.asarray(bound)<=0):
        raise ValueError('Finite values and a positive residual envelope required')
    normal=(a.T@a)/n;rhs=a.T@values/n
    if linear_term is not None:rhs-=np.asarray(linear_term,float)
    p=penalty.tocsc()+sparse.eye(a.shape[1],format='csc')*1e-10
    constraint=a;lower=values-bound;upper=values+bound
    if coefficient_lower is not None or coefficient_upper is not None:
        count=a.shape[1];cl=np.full(count,-np.inf) if coefficient_lower is None else np.broadcast_to(coefficient_lower,(count,));cu=np.full(count,np.inf) if coefficient_upper is None else np.broadcast_to(coefficient_upper,(count,))
        if np.any(cl>cu) or np.isnan(cl).any() or np.isnan(cu).any():raise ValueError('Inconsistent coefficient bounds')
        constraint=sparse.vstack([a,sparse.eye(count)],format='csr');lower=np.r_[lower,cl];upper=np.r_[upper,cu]
    nc=constraint.shape[0];c=factorized((p+normal).tocsc())(rhs);v=constraint@c;dual=np.zeros(nc);rho=100.
    gram=constraint.T@constraint/nc;solve=factorized((p+normal+rho*gram).tocsc());converged=False;rho_updates=0
    for i in range(iterations):
        c=solve(rhs+rho*(constraint.T@(v-dual))/nc);ac=constraint@c
        prior=v;v=np.clip(ac+dual,lower,upper);dual+=ac-v
        primal=float(np.max(abs(ac-v)));movement=float(np.max(abs(v-prior)))
        if primal<=max(1e-5,float(np.min(bound))*.002) and movement<=max(1e-5,float(np.min(bound))*.002):converged=True;break
        if (i+1)%100==0:
            dual_residual=float(np.max(abs(rho*(constraint.T@(v-prior))/nc)))
            next_rho=min(rho*2,1e6) if primal>10*dual_residual else(max(rho/2,1.) if dual_residual>10*primal else rho)
            if next_rho!=rho:
                dual*=rho/next_rho;rho=next_rho;solve=factorized((p+normal+rho*gram).tocsc());rho_updates+=1
    error=a@c-values
    return c,{'method':'sparse ADMM sampled residual envelope with bending objective','iterations':i+1,'rho_updates':rho_updates,'final_rho':rho,'converged':converged,'requested_envelope_mm':float(np.max(bound)),'minimum_envelope_mm':float(np.min(bound)),'maximum_sample_residual_mm':float(np.max(abs(error))),'primal_residual_mm':primal,'last_projection_change_mm':movement}

def fit_regions(points,bounds,xcreases=(),ycreases=(),spacing=(4.,3.),bending=.1,linear_shoulders=False,curvature_weight=0.,residual_bound=None):
    """Broad initializer with midpoint-sampled fairness; exact Gram integration
    is applied later by the final semantic-cap bounded solve.
    """
    points=np.asarray(points,float);bounds=np.asarray(bounds,float);ku=_knots(bounds[0,0],bounds[1,0],xcreases,spacing[0]);kv=_knots(bounds[0,1],bounds[1,1],ycreases,spacing[1]);shape=(len(ku)-4,len(kv)-4)
    g=RegionGraph(np.zeros(shape),ku,kv,[bounds[0,0]]+list(xcreases)+[bounds[1,0]],[bounds[0,1]]+list(ycreases)+[bounds[1,1]])
    a=g.design(points[:,:2]);blocks=[a/np.sqrt(len(points))];rhs=[points[:,2]/np.sqrt(len(points))]
    # Sample derivatives inside knot spans; exclude the deliberate derivative jumps.
    x=(np.unique(ku)[:-1]+np.unique(ku)[1:])/2;y=(np.unique(kv)[:-1]+np.unique(kv)[1:])/2;xx,yy=np.meshgrid(x,y,indexing='ij');xy=np.c_[xx.ravel(),yy.ravel()]
    for du,dv,factor in [(2,0,1),(1,1,2),(0,2,1)]:
        matrix=g.design(xy,du,dv);weight=np.full(len(xy),bending*factor)
        if linear_shoulders and dv==2 and len(ycreases)==2:weight[(xy[:,1]<ycreases[0])|(xy[:,1]>ycreases[1])]=1000.
        blocks.append(sparse.diags(np.sqrt(weight/len(xy)))@matrix);rhs.append(np.zeros(len(xy)))
    if curvature_weight:
        matrix=g.design(xy,3,0);blocks.append(matrix*np.sqrt(curvature_weight/len(xy)));rhs.append(np.zeros(len(xy)))
    matrix=sparse.vstack(blocks).tocsr();normal=(matrix.T@matrix).tocsc();ridge=1e-12*float(np.mean(normal.diagonal()));coeff=spsolve(normal+sparse.eye(normal.shape[0],format='csc')*ridge,matrix.T@np.concatenate(rhs))
    if not np.isfinite(coeff).all():raise ValueError('Region graph fit did not converge')
    bounded=None
    if residual_bound is not None:
        penalty=normal-(a.T@a)/len(points)
        coeff,bounded=bounded_fair_solve(a,points[:,2],penalty,residual_bound)
    g.z=coeff.reshape(shape);error=a@coeff-points[:,2]
    report={'method':'joint physical XY cubic graph fit with second-derivative bending and C1 region joins','poles':list(shape),'pole_count':int(np.prod(shape)),'height_residual_mm':{'rms':float(np.sqrt(np.mean(error**2))),'p95':float(np.quantile(abs(error),.95)),'max':float(max(abs(error)))},'x_region_positions_mm':list(xcreases),'y_region_positions_mm':list(ycreases),'interior_region_continuity':'C1/G1 exact shared value and first derivatives','bending_weight_mm4':bending,'longitudinal_curvature_variation_weight_mm6':curvature_weight,'linear_shoulder_penalty':linear_shoulders,'solver':'sparse normal equations with relative 1e-12 diagonal regularization','fairness':g.fairness(),'bounded_fit':bounded}
    return g,report


def detect_roof_regions(top,bottom):
    xs=np.unique(top[:,0]);rows=[];shoulders=[]
    for x in xs:
        p=top[top[:,0]==x];q=bottom[bottom[:,0]==x]
        if not len(q):continue
        h=p[:,2]-np.median(q[:,2]);peak=np.quantile(h,.95);rows.append([x,peak])
        if peak>0:
            ids=np.flatnonzero(h>.97*max(h))
            if len(ids)>1:shoulders.append([x,peak,p[ids[0],1],p[ids[-1],1]])
    rows=np.array(rows);height=float(np.median(rows[rows[:,1]>np.quantile(rows[:,1],.5),1]));creases=[]
    for side in [0,1]:
        mask=(rows[:,1]>.15*height)&(rows[:,1]<.85*height)&((rows[:,0]<np.median(xs)) if side==0 else(rows[:,0]>np.median(xs)))
        if mask.sum()<4:raise ValueError('No source-supported end ramp')
        slope,offset=np.polyfit(rows[mask,0],rows[mask,1],1);creases.append(float((height-offset)/slope))
    shoulders=np.array(shoulders);chosen=shoulders[shoulders[:,1]>.95*height];ycreases=np.median(chosen[:,2:],axis=0).tolist()
    return creases,ycreases,{'peak_layer_height_mm':height,'ramp_fit_samples':len(rows),'shoulder_fit_sections':len(chosen),'method':'fit end height ramps and detect shoulder transitions from source section height profiles'}
