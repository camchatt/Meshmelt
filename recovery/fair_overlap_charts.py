"""Compact overlapping spline corrections and exact CAD atlas assembly."""
import numpy as np
from scipy import sparse
from .fair_regions import _basis,_product,bounded_fair_solve
from .semantic_rims import _surface_arrays,_occ
from .fair_local_charts import chart_coordinates,graph_height_metric


def cross_gram(ka,kb,derivative,lo,hi):
    """Exact integral of two cubic derivative bases over their overlap."""
    nodes,weights=np.polynomial.legendre.leggauss(4);breaks=np.unique(np.r_[lo,ka[(ka>lo)&(ka<hi)],kb[(kb>lo)&(kb<hi)],hi]);a=breaks[:-1];b=breaks[1:];x=((a[:,None]+b[:,None])/2+(b-a)[:,None]*nodes/2).ravel();w=((b-a)[:,None]*weights/2).ravel();da=_basis(x,ka,3,derivative);db=_basis(x,kb,3,derivative);return (da.T@sparse.diags(w)@db).tocsc()


def make_chart(surface,spec):
    def canonical(value,axis):
        knots=np.array([getattr(surface,axis+'Knot')(i) for i in range(1,getattr(surface,'Nb'+axis+'Knots')()+1)]);nearest=knots[np.argmin(abs(knots-value))]
        return float(nearest) if abs(nearest-value)<1e-10 else float(np.round(value,12))
    bounds=[canonical(value,'U' if i<2 else 'V') for i,value in enumerate(spec['bounds'])];patch=surface.Copy();patch.Segment(*map(float,bounds));u0,u1,v0,v1=bounds
    for axis,knots in [('U',np.arange(u0+spec['spacing'][0],u1,spec['spacing'][0])),('V',np.arange(v0+spec['spacing'][1],v1,spec['spacing'][1]))]:
        for value in knots:getattr(patch,'Insert'+axis+'Knot')(canonical(value,axis),1,1e-12,False)
    p,ku,kv=_surface_arrays(patch);free=np.zeros(p.shape[:2],bool);va=0 if spec.get('free_outer_v') and v0==surface.Bounds()[2] else 3;vb=p.shape[1] if spec.get('free_outer_v') and v1==surface.Bounds()[3] else p.shape[1]-3;free[3:-3,va:vb]=True
    if not free.any():raise ValueError('Local correction chart needs at least seven poles per direction')
    return {'bounds':bounds,'free_outer_v':bool(spec.get('free_outer_v')),'poles':p,'ku':ku,'kv':kv,'free':np.flatnonzero(free.ravel())}


def fit_overlap_charts(surface,points,specs,envelope=.09,fairness=10.,iterations=4000,problem_observer=None):
    """Solve source constraints jointly; internal chart boundaries have zero C2 jets.

    Cross-chart and background terms use exact derivative-product integrals.
    Source data outside the union is reported separately, never certified away.
    """
    original,ku,kv=_surface_arrays(surface);points=np.asarray(points);uv=chart_coordinates(surface,points,(original,ku,kv));valid=(uv[:,1]>=0)&(uv[:,1]<=1);points=points[valid];uv=uv[valid];base=_product(_basis(uv[:,0],ku,3),_basis(uv[:,1],kv,3))@original[:,:,2].ravel();metric=graph_height_metric(surface,points,(original,ku,kv));charts=[make_chart(surface,spec) for spec in specs];raw_count=sum(len(c['free']) for c in charts);owners=set()
    for chart in charts:
        nv=chart['poles'].shape[1];unique=[]
        for index in chart['free']:
            i,j=divmod(int(index),nv);key=(tuple(chart['ku'][i:i+5]),tuple(chart['kv'][j:j+5]))
            if key not in owners:owners.add(key);unique.append(index)
        chart['free']=np.asarray(unique,dtype=int)
    charts=[c for c in charts if len(c['free'])];blocks=[];covered=np.zeros(len(points),bool)
    for chart in charts:
        a,b,c,d=chart['bounds'];mask=(uv[:,0]>=a)&(uv[:,0]<=b)&(uv[:,1]>=c)&(uv[:,1]<=d);ids=np.flatnonzero(mask);covered|=mask;matrix=_product(_basis(uv[mask,0],chart['ku'],3),_basis(uv[mask,1],chart['kv'],3))[:,chart['free']].tocoo();blocks.append(sparse.coo_matrix((matrix.data,(ids[matrix.row],matrix.col)),shape=(len(points),len(chart['free']))).tocsr())
    design=sparse.hstack(blocks,format='csr');design.eliminate_zeros();covered=np.asarray(design.getnnz(axis=1)>0).ravel();fit=design[covered];width=float(np.median(original[:,-1,1]-original[:,0,1]));span=max(c['bounds'][1] for c in charts)-min(c['bounds'][0] for c in charts);weights=[(2,0,.1),(0,2,.1),(1,1,.2),(3,0,50.),(0,3,1.)];sizes=[len(c['free']) for c in charts];penalties=[[None]*len(charts) for _ in charts];linear=[]
    for i,ca in enumerate(charts):
        a,b,c,d=ca['bounds'];cross=sparse.csc_matrix((len(ca['free']),original.shape[0]*original.shape[1]))
        for du,dv,w in weights:cross+=sparse.kron(cross_gram(ca['ku'],ku,du,a,b),cross_gram(ca['kv'],kv,dv,c,d),format='csc')[ca['free']]*w*fairness/span/width**(2*dv)
        linear.append(cross@original[:,:,2].ravel())
        for j in range(i,len(charts)):
            cb=charts[j];e,f,g,h=cb['bounds'];lo=max(a,e);hi=min(b,f);vl=max(c,g);vh=min(d,h);block=sparse.csc_matrix((sizes[i],sizes[j]))
            if hi>lo and vh>vl:
                for du,dv,w in weights:block+=sparse.kron(cross_gram(ca['ku'],cb['ku'],du,lo,hi),cross_gram(ca['kv'],cb['kv'],dv,vl,vh),format='csc')[ca['free']][:,cb['free']]*w*fairness/span/width**(2*dv)
            penalties[i][j]=block;penalties[j][i]=block.T
    penalty=sparse.bmat(penalties,format='csc')
    if problem_observer is not None:problem_observer(charts,points,covered,base,metric)
    coef,report=bounded_fair_solve(fit,points[covered,2]-base[covered],penalty,envelope*metric[covered],iterations=iterations,linear_term=np.concatenate(linear));offset=0
    for chart,size in zip(charts,sizes):
        delta=np.zeros(chart['poles'].shape[:2]);delta.ravel()[chart['free']]=coef[offset:offset+size];chart['delta']=delta;offset+=size
    residual=base+design@coef-points[:,2];report.update({'chart_count':len(charts),'coefficient_count':len(coef),'duplicate_basis_columns_removed':raw_count-len(coef),'covered_samples':int(covered.sum()),'covered_linearized_normal_max_mm':float(np.max(abs(residual[covered])/metric[covered])),'outside_union_linearized_normal_max_mm':float(np.max(abs(residual[~covered])/metric[~covered],initial=0.)),'boundary_continuity':'internal chart boundaries have exactly zero C2 jets; physical cap perimeter corrections require matching rim jets','outer_cap_jets_changed':any(c.get('free_outer_v') for c in charts),'energy':'exact base/correction and correction/correction derivative cross terms'})
    return charts,report


def absorb_matching_corrections(surface,charts):
    """Fold exact original-basis corrections into the original sparse pole net."""
    p,ku,kv=_surface_arrays(surface);registry={(tuple(ku[i:i+5]),tuple(kv[j:j+5])):(i,j) for i in range(p.shape[0]) for j in range(p.shape[1])};remaining=[];count=0
    for chart in charts:
        delta=chart['delta'].copy();nv=delta.shape[1]
        for index in chart['free']:
            i,j=divmod(int(index),nv);key=(tuple(chart['ku'][i:i+5]),tuple(chart['kv'][j:j+5]))
            if key in registry:
                u,v=registry[key];p[u,v,2]+=delta[i,j];delta[i,j]=0.;count+=1
        if np.any(delta):remaining.append({**chart,'delta':delta})
    return _occ(p,ku,kv),remaining,{'coefficients_absorbed_without_new_global_knots':count,'remaining_local_charts':len(remaining)}


def atlas_parts(surface,charts):
    """Exact native knot insertion and pole addition on local arrangement cells."""
    surface,charts,_=absorb_matching_corrections(surface,charts)
    cells=[tuple(surface.Bounds())]
    for chart in charts:
        u0,u1,v0,v1=chart['bounds'];next_cells=[]
        for a,b,c,d in cells:
            e=max(a,u0);f=min(b,u1);g=max(c,v0);h=min(d,v1)
            if f<=e or h<=g:next_cells.append((a,b,c,d));continue
            next_cells.extend(bounds for bounds in [(a,e,c,d),(f,b,c,d),(e,f,c,g),(e,f,h,d),(e,f,g,h)] if bounds[1]-bounds[0]>1e-10 and bounds[3]-bounds[2]>1e-10)
        cells=next_cells
    parts=[]
    for bounds in cells:
        a,b,c,d=bounds;base=surface.Copy();base.Segment(*map(float,bounds));active=[]
        for chart in charts:
            e,f,g,h=chart['bounds']
            if e<=(a+b)/2<=f and g<=(c+d)/2<=h:
                p=chart['poles'].copy();p[:,:,2]=chart['delta'];delta=_occ(p,chart['ku'],chart['kv']);delta.Segment(*map(float,bounds));active.append(delta)
        if active:
            surfaces=[base]+active
            for axis in ['U','V']:
                common={}
                for s in surfaces:
                    for i in range(1,getattr(s,'Nb'+axis+'Knots')()+1):
                        knot=getattr(s,axis+'Knot')(i);mult=getattr(s,axis+'Multiplicity')(i);common[knot]=max(common.get(knot,0),mult)
                for s in surfaces:
                    for knot,mult in sorted(common.items()):getattr(s,'Insert'+axis+'Knot')(float(knot),int(mult),1e-12,False)
            p,ku,kv=_surface_arrays(base)
            for delta in active:
                dp,dk,dv=_surface_arrays(delta)
                if dp.shape!=p.shape or not np.array_equal(dk,ku) or not np.array_equal(dv,kv):raise ValueError('Local atlas common knot basis failed')
                p[:,:,2]+=dp[:,:,2]
            base=_occ(p,ku,kv)
        parts.append(base)
    return parts


class AtlasSupport:
    """Native rectangular CAD atlas with explicit physical parameter dispatch."""
    def __init__(self,base,parts):
        self.base=base;self.parts=parts;self.bounds=base.Bounds();self.uk=np.unique(np.concatenate([[s.UKnot(i) for i in range(1,s.NbUKnots()+1)] for s in parts]))
    def Bounds(self):return self.bounds
    def _at(self,u,v):
        for part in self.parts:
            a,b,c,d=part.Bounds()
            if a-1e-10<=u<=b+1e-10 and c-1e-10<=v<=d+1e-10:return part
        raise ValueError('Point outside CAD atlas')
    def Value(self,u,v):return self._at(u,v).Value(u,v)
    def D1(self,u,v,p,du,dv):return self._at(u,v).D1(u,v,p,du,dv)
    def UIso(self,u):
        if u not in self.bounds[:2]:raise ValueError('Interior atlas iso requires an exact composite curve')
        # The current atlas protects both longitudinal end jets.
        return self.base.UIso(u)
    def NbUKnots(self):return len(self.uk)
    def UKnot(self,i):return float(self.uk[i-1])
    def section_parameters(self,u):
        values=[]
        for part in self.parts:
            a,b,c,d=part.Bounds()
            if a-1e-10<=u<=b+1e-10:values.extend(part.VKnot(i) for i in range(1,part.NbVKnots()+1))
        values=np.unique(values);return np.unique(np.r_[values,(values[:-1]+values[1:])/2])


def residual_chart_specs(surface,points,residual,target,limit=12):
    """Add compact detail only at separated source-supported fit violations."""
    points=np.asarray(points);residual=np.asarray(residual);uv=chart_coordinates(surface,points);metric=graph_height_metric(surface,points);a,b,c,d=surface.Bounds();width=(surface.Value((a+b)/2,d).Y()-surface.Value((a+b)/2,c).Y())/(d-c);radius=20*target;chosen=[];specs=[]
    for i in np.argsort(abs(residual)/metric)[::-1]:
        if abs(residual[i])/metric[i]<=target*1.05:break
        if chosen and np.min(np.linalg.norm(points[chosen,:2]-points[i,:2],axis=1))<radius:continue
        u,v=uv[i];specs.append({'bounds':[max(a,u-radius),min(b,u+radius),max(c,v-radius/width),min(d,v+radius/width)],'spacing':[target*2.5,target*3.5/width],'source_evidence':'localized residual against original source samples','source_point':points[i].tolist()});chosen.append(i)
        if len(specs)>=limit:break
    return specs
