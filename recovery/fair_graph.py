"""Opt-in fair graph supports; no topology or manufacturing acceptance implied.

Coordinates use physical XY graph correspondence. A regularized reduced tensor
net replaces exact interpolation; callers must retain features and trim/fuse
independently. Reuses mesh2cad's second-difference operator and OCCT conversion.
"""
from dataclasses import dataclass
import numpy as np
from scipy import sparse
from scipy.interpolate import BSpline
from scipy.sparse.linalg import lsqr
from mesh2cad.freeform import _smoother


def knots(count, degree):
    if count <= degree or degree < 1:
        raise ValueError('Insufficient poles for degree')
    return np.r_[np.zeros(degree), np.linspace(0, 1, count-degree+1), np.ones(degree)]


def tensor_design(uv, shape, degrees):
    """Local-support row product, avoiding the old dense tensor expansion."""
    bu=BSpline.design_matrix(uv[:,0], knots(shape[0],degrees[0]),degrees[0]).tocsr()
    bv=BSpline.design_matrix(uv[:,1], knots(shape[1],degrees[1]),degrees[1]).tocsr()
    rows=[]; cols=[]; data=[]
    for i in range(len(uv)):
        a,b=bu.indptr[i:i+2];c,d=bv.indptr[i:i+2]
        rows.extend([i]*((b-a)*(d-c)))
        cols.extend((bu.indices[a:b,None]*shape[1]+bv.indices[None,c:d]).ravel())
        data.extend((bu.data[a:b,None]*bv.data[None,c:d]).ravel())
    return sparse.csr_matrix((data,(rows,cols)),shape=(len(uv),int(np.prod(shape))))


@dataclass
class FairGraph:
    z: np.ndarray
    bounds: np.ndarray
    degrees: tuple

    def evaluate(self, xy):
        xy=np.asarray(xy,float)
        uv=(xy-self.bounds[0])/np.ptp(self.bounds,axis=0)
        z=tensor_design(uv,self.z.shape,self.degrees)@self.z.ravel()
        return np.column_stack((xy,z))

    def to_occ(self):
        from OCP.Geom import Geom_BSplineSurface
        from OCP.TColgp import TColgp_Array2OfPnt
        from OCP.TColStd import TColStd_Array1OfReal,TColStd_Array1OfInteger
        from OCP.gp import gp_Pnt
        nu,nv=self.z.shape;ku=knots(nu,self.degrees[0]);kv=knots(nv,self.degrees[1])
        gu=np.array([np.mean(ku[i+1:i+self.degrees[0]+1]) for i in range(nu)])
        gv=np.array([np.mean(kv[i+1:i+self.degrees[1]+1]) for i in range(nv)])
        x=self.bounds[0,0]+gu*np.ptp(self.bounds,axis=0)[0]
        y=self.bounds[0,1]+gv*np.ptp(self.bounds,axis=0)[1]
        p=TColgp_Array2OfPnt(1,nu,1,nv)
        for i in range(nu):
            for j in range(nv):p.SetValue(i+1,j+1,gp_Pnt(float(x[i]),float(y[j]),float(self.z[i,j])))
        def km(k):
            vals,mults=np.unique(k,return_counts=True)
            a=TColStd_Array1OfReal(1,len(vals));m=TColStd_Array1OfInteger(1,len(vals))
            for i,(v,n) in enumerate(zip(vals,mults)):a.SetValue(i+1,float(v));m.SetValue(i+1,int(n))
            return a,m
        uk,um=km(ku);vk,vm=km(kv)
        return Geom_BSplineSurface(p,uk,vk,um,vm,*self.degrees)


def fit_graph(points, poles=(48,4), degrees=(3,1), bending_weight=100., bounds=None):
    """Minimize mean height residual plus physical second-difference bending.

    Bending weight has units mm^4. All samples have equal weight; no outlier or
    deliberate feature is silently removed. Graph projection and input sampling
    are the caller's responsibility; errors below are height errors, not normal
    distances or complete CAD fidelity.
    """
    points=np.asarray(points,float)
    if points.ndim!=2 or points.shape[1]!=3 or len(points)<16 or not np.isfinite(points).all():
        raise ValueError('Finite XYZ graph samples required')
    if bending_weight<0:raise ValueError('Nonnegative bending weight required')
    bounds=np.array([points[:,:2].min(0),points[:,:2].max(0)]) if bounds is None else np.asarray(bounds,float)
    span=np.ptp(bounds,axis=0)
    if np.any(span<=0):raise ValueError('Graph domain must have positive extent')
    uv=(points[:,:2]-bounds[0])/span
    if np.any(uv<0) or np.any(uv>1):raise ValueError('Samples outside graph bounds')
    a=tensor_design(uv,poles,degrees);s=_smoother(*poles).tocsr()
    # Existing operator orders transverse rows, then longitudinal rows.
    n_y=poles[0]*max(0,poles[1]-2)
    h=span/np.maximum(np.array(poles)-np.array(degrees),1)
    weights=np.r_[np.full(n_y,1/h[1]**2),np.full(s.shape[0]-n_y,1/h[0]**2)]
    physical=sparse.diags(weights)@s
    blocks=[a/np.sqrt(len(points))];rhs=[points[:,2]/np.sqrt(len(points))]
    if len(weights) and bending_weight:
        blocks.append(physical*np.sqrt(bending_weight/len(weights)));rhs.append(np.zeros(len(weights)))
    result=lsqr(sparse.vstack(blocks),np.concatenate(rhs),atol=1e-11,btol=1e-11,iter_lim=5000)
    if result[1] not in (1,2):raise RuntimeError('Fair graph solve did not converge: '+str(result[1]))
    graph=FairGraph(result[0].reshape(poles),bounds,tuple(degrees))
    residual=a@result[0]-points[:,2]
    report={'poles':list(poles),'pole_count':int(np.prod(poles)),'degrees':list(degrees),'samples':len(points),
            'bending_weight_mm4':bending_weight,'solve_iterations':int(result[2]),
            'height_residual_mm':{'rms':float(np.sqrt(np.mean(residual**2))),'p95':float(np.quantile(abs(residual),.95)),'maximum':float(max(abs(residual)))},
            'physical_control_second_difference_rms_per_mm':float(np.sqrt(np.mean((physical@result[0])**2))) if len(weights) else 0.,
            'source_samples_removed':0,'classification':'untrimmed_fair_graph_support_prototype',
            'complete_solid':False,'requires_original_source_distance_and_feature_validation':True}
    return graph,report
