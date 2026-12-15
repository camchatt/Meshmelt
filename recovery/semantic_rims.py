"""Source-derived semantic rim strips with constrained shared cap tangents.

This module fits outer section arcs independently of the broad cap supports.
It never parameterizes a whole closed profile by arclength.
"""
import numpy as np
from scipy import sparse
from scipy.interpolate import BSpline
from scipy.sparse.linalg import spsolve
from .fair_regions import _basis


def clipped_outer_arc(profile, y, side):
    """Clip a closed section at a transverse cap boundary; retain outer arc."""
    p=np.asarray(profile);segments=[]
    for a,b in zip(p[:-1],p[1:]):
        inside_a=(a[1]<=y) if side==0 else(a[1]>=y)
        inside_b=(b[1]<=y) if side==0 else(b[1]>=y)
        if inside_a and inside_b:segments.append((a,b))
        elif inside_a!=inside_b:
            q=a+(b-a)*((y-a[1])/(b[1]-a[1]))
            segments.append((a,q) if inside_a else(q,b))
    chains=[]
    for a,b in segments:
        if chains and np.linalg.norm(chains[-1][-1]-a)<1e-7:chains[-1].append(b)
        else:chains.append([a,b])
    if len(chains)>1 and np.linalg.norm(chains[-1][-1]-chains[0][0])<1e-7:
        chains[0]=chains[-1][:-1]+chains[0];chains.pop()
    valid=[np.array(c) for c in chains if abs(c[0][1]-y)<1e-6 and abs(c[-1][1]-y)<1e-6]
    if len(valid)!=1:raise ValueError('Rim section does not have one unambiguous outer arc: '+str((p[0,0],y,side,p[:,1].min(),p[:,1].max(),len(chains),[(c[0][1],c[-1][1]) for c in chains])))
    arc=valid[0]
    if arc[0,2]<arc[-1,2]:arc=arc[::-1]
    return arc


def outer_arc(profile,y,side,count=65,anchor=False):
    arc=clipped_outer_arc(profile,y,side)
    distance=np.r_[0,np.cumsum(np.linalg.norm(np.diff(arc,axis=0),axis=1))]
    t=np.linspace(0,distance[-1],count)
    if anchor:
        extreme=np.min(arc[:,1]) if side==0 else np.max(arc[:,1])
        plateau=np.flatnonzero(abs(arc[:,1]-extreme)<=max(np.ptp(arc[:,1]),1.)*1e-9)
        # A planar outer wall has no unique extremal vertex. Its arc-length
        # midpoint is invariant to triangulation and closed-loop start index.
        tip_distance=float((distance[plateau[0]]+distance[plateau[-1]])*.5)
        if 0<tip_distance<distance[-1]:
            split=int(round((count-1)*.75));t=np.r_[np.linspace(0,tip_distance,split+1),np.linspace(tip_distance,distance[-1],count-split)[1:]]
    return np.column_stack([np.interp(t,distance,arc[:,j]) for j in range(3)]),float(distance[-1])


def _occ(poles,ku,kv):
    from mesh2cad.freeform import BSplineSurf,to_occ
    return to_occ(BSplineSurf(poles,ku,kv,3))


def fit_strips(stations,profiles,top,bottom,upper=False,fit_bound=None,excluded_bottom=(),source_mesh=None,bounded_rims=False,support_observer=None,excluded_common=(),fairness_scale=1.,extra_knots=(),extra_v_knots=(),refinement_passes=0):
    """Fit four C1-connected semantic supports around a section family."""
    x=np.asarray(stations);lo,hi=x[[0,-1]];span=hi-lo
    widths=np.array([np.ptp(p[:,1]) for p in profiles]);heights=np.array([np.ptp(p[:,2]) for p in profiles]);thickness=float(np.median(heights))
    inset=np.minimum(widths*.2,thickness*(1.6 if fit_bound is not None and not upper else .8))
    yl=np.array([p[:,1].min() for p in profiles])+inset
    yr=np.array([p[:,1].max() for p in profiles])-inset
    # Move the cap boundary inside any local rolled/grooved lip.
    for i,p in enumerate(profiles):
        for side,ys in [(0,yl),(1,yr)]:
            for attempt in range(30):
                try:outer_arc(p,float(ys[i]),side);break
                except ValueError:ys[i]+=(1 if side==0 else -1)*thickness*.1
            else:raise ValueError('No single outer rim arc inside source section')
    end=min(8.,span*.1)
    interior=np.unique(np.r_[np.arange(lo+.05,lo+end,.2),np.arange(lo+end,hi-end,(1.25 if fit_bound is not None else 2.) if upper else 4.),np.arange(hi-end,hi-.04,.2)])
    if fit_bound is not None:
        near=thickness*np.array([.005,.01,.02,.04,.08,.16,.32,.64])
        interior=np.unique(np.r_[interior,lo+near,hi-near]);interior=interior[(interior>lo)&(interior<hi)]
    if extra_knots:
        for knot in np.asarray(extra_knots):
            if lo<knot<hi and np.min(abs(interior-knot),initial=np.inf)>max(span,1.)*1e-11:interior=np.sort(np.r_[interior,knot])
    ku=np.r_[[lo]*4,interior,[hi]*4];nu=len(ku)-4
    bu=_basis(x,ku,3);q=(np.unique(ku)[:-1]+np.unique(ku)[1:])/2
    d2=_basis(q,ku,3,2);d3=_basis(q,ku,3,3)
    # End curvature belongs to the source footprint, not to a longitudinal ripple.
    weights=np.where((q<lo+end)|(q>hi-end),1e-7,1.)
    reg=d2.T@sparse.diags(weights*.1)@d2+d3.T@sparse.diags(weights*50.)@d3
    normal=(bu.T@bu+reg).tocsc();identity=np.array([np.mean(ku[i+1:i+4]) for i in range(nu)])
    fitted_y=np.column_stack([spsolve(normal,bu.T@y) for y in [yl,yr]])
    yfit=bu@fitted_y
    if fit_bound is not None and not upper:
        # Keep the smoothed cap boundaries on the safe interior side of every
        # source-verified unambiguous outer arc, including rolled end lips.
        fitted_y[:,0]+=max(0.,float(np.max(yl-yfit[:,0])))+fit_bound*.05
        fitted_y[:,1]-=max(0.,float(np.max(yfit[:,1]-yr)))+fit_bound*.05
        yfit=bu@fitted_y
    arcs=[[],[]];lengths=[[],[]]
    for i,p in enumerate(profiles):
        for side in [0,1]:
            arc,length=outer_arc(p,float(yfit[i,side]),side,count=129 if upper else 65,anchor=upper)
            arcs[side].append(arc);lengths[side].append(length)
    v=np.linspace(0,1,129 if upper else 65);kv=np.r_[[0.]*4,(np.linspace(0,1,49 if fit_bound is not None else 25)[1:-1] if upper else (np.linspace(0,1,17)[1:-1] if fit_bound is not None else [])),[1.]*4];
    if extra_v_knots:
        for knot in np.asarray(extra_v_knots):
            if 0<knot<1 and np.min(abs(kv-knot))>1e-11:kv=np.sort(np.r_[kv,knot])
    bv=_basis(v,kv,3);nv=len(kv)-4
    # First fit fair target caps, retaining their established physical normal flow.
    caps=[];target_errors=[];bounded_caps=[]
    for support,is_bottom in [(top,False),(bottom,True)]:
        data=np.empty((len(x),len(v),3))
        for i,xx in enumerate(x):
            for j,vv in enumerate(v):
                yy=yfit[i,0]*(1-vv)+yfit[i,1]*vv;p=support.Value(float(xx),float(yy));data[i,j]=[xx,yy,p.Z()]
        source_data=data[:,:,2].copy();source_mask=np.ones(source_data.shape,bool);source_lower=source_data.copy();source_upper=source_data.copy()
        if fit_bound is not None:
            for i,p in enumerate(profiles):
                aa=p[:-1];bb=p[1:]
                for j,yy in enumerate(data[i,:,1]):
                    mask=((aa[:,1]-yy)*(bb[:,1]-yy)<=0)&(abs(bb[:,1]-aa[:,1])>1e-12)
                    zz=aa[mask,2]+(yy-aa[mask,1])/(bb[mask,1]-aa[mask,1])*(bb[mask,2]-aa[mask,2])
                    source_mask[i,j]=len(zz)>=2
                    if len(zz):
                        source_lower[i,j]=min(zz);source_upper[i,j]=max(zz);source_data[i,j]=min(zz) if is_bottom else max(zz)
            for bounds in list(excluded_common)+(list(excluded_bottom) if is_bottom else []):
                    a,b=np.asarray(bounds);source_mask&=~((data[:,:,0]>=a[0])&(data[:,:,0]<=b[0])&(data[:,:,1]>=a[1])&(data[:,:,1]<=b[1]))
        # Restrict tip sections to their measured material thickness; no truncation.
        blend=np.clip(np.minimum(x-lo,hi-x)/max(thickness,1.),0,1)
        for i in np.flatnonzero(blend<1):
            for j,yy in enumerate(data[i,:,1]):
                a=profiles[i][:-1];b=profiles[i][1:];mask=((a[:,1]-yy)*(b[:,1]-yy)<=0)&(abs(b[:,1]-a[:,1])>1e-12)
                z=a[mask,2]+(yy-a[mask,1])/(b[mask,1]-a[mask,1])*(b[mask,2]-a[mask,2])
                if len(z):data[i,j,2]=blend[i]*data[i,j,2]+(1-blend[i])*(min(z) if is_bottom else max(z))
        # Tensor projection is an approximation of the fair support, not raw noise.
        vc=np.linalg.lstsq(bv.toarray(),np.moveaxis(data,1,0).reshape(len(v),-1),rcond=None)[0].reshape(nv,len(x),3).transpose(1,0,2)
        coefficients=np.empty((nu,nv,3))
        for j in range(nv):
            for k in range(3):coefficients[:,j,k]=spsolve((bu.T@bu+reg*1e-6+sparse.eye(nu)*1e-12).tocsc(),bu.T@vc[:,j,k])
        fit_record=None
        if fit_bound is not None:
            from .fair_regions import bounded_fair_solve
            selected=source_mask.copy();selected[:,1::2]=False
            design=sparse.kron(bu,bv,format='csr')[selected.ravel()]
            from .fair_regions import derivative_gram
            width=float(np.median(yfit[:,1]-yfit[:,0]));penalty=sparse.csc_matrix((nu*nv,nu*nv))
            gu={d:derivative_gram(ku,3,d,(lambda u:np.where((u<lo+end)|(u>hi-end),1e-5,1.)) if (not upper and d>0) else None) for d in range(4)};gv={d:derivative_gram(kv,3,d) for d in range(4)}
            for du,dv,weight in [(2,0,.1),(0,2,.1),(1,1,.2),(3,0,50.),(0,3,1.)]:
                penalty+=sparse.kron(gu[du],gv[dv],format='csc')*(weight*fairness_scale/(hi-lo)/width**(2*dv))
            # Linearized slope-weighted height envelope from the original
            # fair support. Final nearest-surface validation is authoritative.
            zu=np.einsum('iu,uv,jv->ij',_basis(x,ku,3,1).toarray(),coefficients[:,:,2],bv.toarray())
            zv=np.einsum('iu,uv,jv->ij',bu.toarray(),coefficients[:,:,2],_basis(v,kv,3,1).toarray())
            yu=np.einsum('iu,uv,jv->ij',_basis(x,ku,3,1).toarray(),coefficients[:,:,1],bv.toarray())
            yv=(yfit[:,1]-yfit[:,0])[:,None];zy=zv/yv;zx=zu-zy*yu
            envelope=fit_bound*np.minimum(np.sqrt(1+zx*zx+zy*zy),2. if upper else 1.3)
            fit_values=source_data[selected];fit_envelope=envelope[selected];fit_points=data[selected]
            if source_mesh is not None:
                from scipy.interpolate import RegularGridInterpolator
                from .fair_regions import _product
                points=np.vstack([source_mesh.vertices,source_mesh.triangles_center]);normals=np.vstack([source_mesh.vertex_normals,source_mesh.face_normals]);mask=(points[:,0]>=lo)&(points[:,0]<=hi)&((normals[:,2]<-.1) if is_bottom else(normals[:,2]>.1));points=points[mask]
                px=_basis(points[:,0],ku,3);edges=px@fitted_y;pv=(points[:,1]-edges[:,0])/(edges[:,1]-edges[:,0]);mask=(pv>=0)&(pv<=1);points=points[mask];pv=pv[mask]
                queries=np.c_[points[:,0],pv];low=RegularGridInterpolator((x,v),source_lower)(queries);high=RegularGridInterpolator((x,v),source_upper)(queries)
                mask=(points[:,2]>=low-fit_bound*4)&(points[:,2]<=high+fit_bound*4)&((points[:,2]<(low+high)/2) if is_bottom else(points[:,2]>=(low+high)/2))
                for bounds in list(excluded_common)+(list(excluded_bottom) if is_bottom else []):
                        a,b=np.asarray(bounds);mask&=~((points[:,0]>=a[0])&(points[:,0]<=b[0])&(points[:,1]>=a[1])&(points[:,1]<=b[1]))
                points=points[mask];pv=pv[mask];px=_basis(points[:,0],ku,3);py=_basis(pv,kv,3);extra=_product(px,py)
                dx=_product(_basis(points[:,0],ku,3,1),py);dy=_product(px,_basis(pv,kv,3,1))
                zu=dx@coefficients[:,:,2].ravel();zv=dy@coefficients[:,:,2].ravel();yu=dx@coefficients[:,:,1].ravel();edges=px@fitted_y;zy=zv/(edges[:,1]-edges[:,0]);zx=zu-zy*yu
                extra_envelope=fit_bound*np.minimum(np.sqrt(1+zx*zx+zy*zy),2. if upper else 1.3)
                design=sparse.vstack([design,extra],format='csr');fit_values=np.r_[fit_values,points[:,2]];fit_envelope=np.r_[fit_envelope,extra_envelope];fit_points=np.vstack([fit_points,points])
            values,fit_record=bounded_fair_solve(design,fit_values,penalty,fit_envelope,iterations=600 if refinement_passes else 1800)
            coefficients[:,:,2]=values.reshape(nu,nv)
            residual=design@values-fit_values;worst=np.argsort(abs(residual)-fit_envelope)[-12:];fit_record['worst_samples']=[{'point':fit_points[i].tolist(),'source_z':float(fit_values[i]),'residual_mm':float(residual[i])} for i in worst]
        coefficients[:,:,0]=identity[:,None]
        # Exact shared XY boundary functions and transverse linearity.
        gv=np.array([np.mean(kv[j+1:j+4]) for j in range(nv)])
        coefficients[:,:,1]=fitted_y[:,0,None]*(1-gv)+fitted_y[:,1,None]*gv
        predicted=np.einsum('iu,uvc,jv->ijc',bu.toarray(),coefficients,bv.toarray());target_errors.append(float(np.max(np.linalg.norm(predicted-data,axis=2))))
        caps.append(coefficients);bounded_caps.append(fit_record)
    if fit_bound is not None and refinement_passes>0:
        xnew=[];vnew=[];ux=np.unique(ku);vx=np.unique(kv)
        for record in bounded_caps:
            if record['primal_residual_mm']<=fit_bound*.05:continue
            for row in record['worst_samples']:
                px,py,_=row['point'];edges=(_basis([px],ku,3)@fitted_y)[0];pv=(py-edges[0])/(edges[1]-edges[0])
                i=int(np.clip(np.searchsorted(ux,px)-1,0,len(ux)-2));j=int(np.clip(np.searchsorted(vx,pv)-1,0,len(vx)-2))
                xnew.append((ux[i]+ux[i+1])/2);vnew.append((vx[j]+vx[j+1])/2)
        if xnew or vnew:
            return fit_strips(stations,profiles,top,bottom,upper,fit_bound,excluded_bottom,source_mesh,bounded_rims,support_observer,excluded_common,fairness_scale,tuple(np.unique(np.r_[extra_knots,xnew])),tuple(np.unique(np.r_[extra_v_knots,vnew])),refinement_passes-1)
    # Extremely thin source tips need a positive thickness constraint, not two independent fits.
    from scipy.optimize import nnls
    for row,i in ([(0,0),(-1,-1)] if upper else []):
        yy=yfit[i,0]*(1-v)+yfit[i,1]*v;aa=profiles[i][:-1];bb=profiles[i][1:];mids=[];gaps=[]
        for y in yy:
            mask=((aa[:,1]-y)*(bb[:,1]-y)<=0)&(abs(bb[:,1]-aa[:,1])>1e-12);zz=aa[mask,2]+(y-aa[mask,1])/(bb[mask,1]-aa[mask,1])*(bb[mask,2]-aa[mask,2]);mids.append((max(zz)+min(zz))/2);gaps.append(max(zz)-min(zz))
        end_basis=_basis(v,np.r_[[0.]*4,[1.]*4],3).toarray();mid_data=end_basis@np.linalg.lstsq(end_basis,mids,rcond=None)[0];gap_data=np.maximum(end_basis@nnls(end_basis,gaps)[0],thickness*.001);mid=np.linalg.lstsq(bv.toarray(),mid_data,rcond=None)[0];gap=nnls(bv.toarray(),gap_data)[0]
        caps[0][row,:,2]=mid+gap/2;caps[1][row,:,2]=mid-gap/2
    if support_observer is not None:support_observer('caps',[_occ(c,ku,kv) for c in caps],bounded_caps)
    rims=[];records=[]
    for side in [0,1]:
        data=np.array(arcs[side]);nc=24 if upper else 18;kr=np.r_[[0.]*4,(np.unique(np.r_[np.linspace(0, .5,9)[1:],np.arange(.515,.86,.015),np.arange(.88,1.,.03)]) if upper else np.linspace(0,1,nc-2)[1:-1]),[1.]*4];nr=len(kr)-4;br=_basis(v,kr,3)
        poles=np.zeros((nu,nr,3));edge=0 if side==0 else -1;adjacent=1 if side==0 else -2
        poles[:,0]=caps[0][:,edge];poles[:,-1]=caps[1][:,edge]
        ratio=float(np.quantile(np.array(lengths[side])/(yr-yl),.01))*.5 if upper else float(np.median(np.array(lengths[side])/(yr-yl)))
        scale=ratio*(kr[4]-kr[3])/(kv[4]-kv[3])
        poles[:,1]=poles[:,0]-scale*(caps[0][:,adjacent]-caps[0][:,edge])
        poles[:,-2]=poles[:,-1]-scale*(caps[1][:,adjacent]-caps[1][:,edge])
        if upper:
            for row,i in [(0,0),(-1,-1)]:
                yt=poles[row,0,1];zt=poles[row,0,2];zb=poles[row,-1,2];extent=abs((profiles[i][:,1].min() if side==0 else profiles[i][:,1].max())-yt);theta=np.interp(v,[0,.75,1],[0,np.pi/2,np.pi]);data[i,:,1]=yt+(-1 if side==0 else 1)*extent*np.sin(theta);data[i,:,2]=(zt+zb)/2+(zt-zb)/2*np.cos(theta)
        fixed=[0,1,nr-2,nr-1];free=np.arange(2,nr-2)
        matrix=sparse.kron(bu,br[:,free],format='csr')
        # Smooth longitudinally; transverse flexibility is reserved for measured rim shape.
        penalty=sparse.kron(reg*(.02 if upper else 1.),sparse.eye(len(free)),format='csc')
        nmat=(matrix.T@matrix+penalty+sparse.eye(matrix.shape[1])*1e-10).tocsc()
        fixed_values=np.einsum('iu,uvc,jv->ijc',bu.toarray(),poles[:,fixed],br[:,fixed].toarray())
        for k in [1,2]:
            rhs=matrix.T@(data[:,:,k]-fixed_values[:,:,k]).ravel()
            if not upper:
                poles[:,free,k]=spsolve(nmat,rhs).reshape(nu,len(free));continue
            fixed_ids=np.r_[np.arange(len(free)),np.arange((nu-1)*len(free),nu*len(free))];known=np.r_[np.linalg.lstsq(br[:,free].toarray(),data[0,:,k]-fixed_values[0,:,k],rcond=None)[0],np.linalg.lstsq(br[:,free].toarray(),data[-1,:,k]-fixed_values[-1,:,k],rcond=None)[0]];unknown=np.setdiff1d(np.arange(nu*len(free)),fixed_ids);coeff=np.zeros(nu*len(free));coeff[fixed_ids]=known;coeff[unknown]=spsolve(nmat[unknown][:,unknown],rhs[unknown]-nmat[unknown][:,fixed_ids]@known);poles[:,free,k]=coeff.reshape(nu,len(free))
        bounded_rim=[]
        if fit_bound is not None and bounded_rims:
            from .fair_regions import bounded_fair_solve
            # Constrain the source arc in separate coordinates while preserving
            # the four shared boundary/tangent control rows exactly.
            selected=np.ones((len(x),len(v)),bool)
            fit_matrix=matrix[selected.ravel()]
            for k in [1,2]:
                values=(data[:,:,k]-fixed_values[:,:,k]).ravel()[selected.ravel()]
                # Keep the already validated longitudinal end jets. Bounds act
                # on the interior coefficients; they cannot replace tip sections.
                end_ids=np.r_[np.arange(3*len(free)),np.arange((nu-3)*len(free),nu*len(free))]
                unknown=np.setdiff1d(np.arange(nu*len(free)),end_ids);known=poles[:,free,k].ravel()[end_ids]
                from .fair_regions import derivative_gram
                reg_fit=penalty/max(1,len(values))
                # Transverse knot clusters require full sampling and a true
                # derivative integral; longitudinal-only regularization leaves
                # entire between-sample arc modes unconstrained.
                transverse_all=derivative_gram(kr,3,2);transverse=transverse_all[free][:,free]
                transverse_weight=1e-7/nu
                reg_fit+=sparse.kron(sparse.eye(nu),transverse,format='csc')*transverse_weight
                fixed_penalty=np.asarray(poles[:,fixed,k]@transverse_all[free][:,fixed].T).ravel()*transverse_weight
                linear=reg_fit[unknown][:,end_ids]@known+fixed_penalty[unknown]
                adjusted=values-fit_matrix[:,end_ids]@known
                upper_bound=lower_bound=None
                if k==1:
                    side_bound=np.repeat(caps[0][:,edge,1],len(free))[unknown]+(-1e-8 if side==0 else 1e-8)
                    if side==0:upper_bound=side_bound
                    else:lower_bound=side_bound
                coefficients,record=bounded_fair_solve(fit_matrix[:,unknown],adjusted,reg_fit[unknown][:,unknown],fit_bound*.7,iterations=1800,linear_term=linear,coefficient_lower=lower_bound,coefficient_upper=upper_bound)
                full=poles[:,free,k].ravel().copy();full[unknown]=coefficients;poles[:,free,k]=full.reshape(nu,len(free));bounded_rim.append(record)
        # The rim must stay outside its inner cap boundary (convex-hull guarantee).
        boundary=caps[0][:,edge,1,None]
        poles[:,free,1]=np.minimum(poles[:,free,1],boundary-1e-8) if side==0 else np.maximum(poles[:,free,1],boundary+1e-8)
        poles[:,:,0]=identity[:,None]
        prediction=np.einsum('iu,uvc,jv->ijc',bu.toarray(),poles,br.toarray());error=np.linalg.norm(prediction-data,axis=2)
        for k,record in zip([1,2],bounded_rim):record['post_projection_full_grid_max_coordinate_residual_mm']=float(np.max(abs(prediction[:,:,k]-data[:,:,k])))
        records.append({'side':side,'poles':[nu,nr],'section_residual_mm':{'p95':float(np.quantile(error,.95)),'max':float(error.max()),'y_p95':float(np.quantile(abs(prediction[:,:,1]-data[:,:,1]),.95)),'z_p95':float(np.quantile(abs(prediction[:,:,2]-data[:,:,2]),.95))},'cap_join':'exact shared control coefficients and collinear first derivatives','bounded_rim':bounded_rim})
        rims.append(_occ(poles,ku,kr))
    surfaces=[_occ(c,ku,kv) for c in caps]+rims
    if support_observer is not None:support_observer('strips',surfaces,records)
    quality=support_quality(surfaces,profiles);end_report=None
    if quality['sampled_self_intersecting_sections']:
        surfaces,end_report=local_end_supports(surfaces,profiles,quality['sampled_self_intersecting_sections'],upper);quality=support_quality(surfaces,profiles)
    if quality['sampled_self_intersecting_sections'] or quality['minimum_sampled_cap_thickness_mm']<=0:raise ValueError('Fair section profile crosses itself or has nonpositive thickness: '+str(quality))
    return surfaces,{'end_regions':end_report,'surface_quality':quality,'method':'separate fair caps and source outer-arc rim strips','cap_projection_max_mm':target_errors,'bounded_caps':bounded_caps,'rims':records,'inset_mm_median':float(np.median(inset))}


def solid_from_strips(surfaces,max_span=25.):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace,BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire,BRepBuilderAPI_Sewing,BRepBuilderAPI_MakeSolid
    from OCP.BRepLib import BRepLib
    from OCP.TopoDS import TopoDS
    from .occ_tools import solid_checks
    top,bottom,left,right=surfaces;lo,hi,_,_=top.Bounds();sew=BRepBuilderAPI_Sewing(1e-6)
    cuts=np.linspace(lo,hi,int(np.ceil((hi-lo)/max_span))+1)
    for support in surfaces:
        for surface in getattr(support,'parts',[support]):
            u0,u1,c,d=surface.Bounds();localcuts=np.r_[u0,cuts[(cuts>u0)&(cuts<u1)],u1]
            for a,b in zip(localcuts[:-1],localcuts[1:]):
                s=surface.Copy();s.Segment(float(a),float(b),c,d);sew.Add(BRepBuilderAPI_MakeFace(s,1e-7).Face())
    for u in [lo,hi]:
        wire=BRepBuilderAPI_MakeWire()
        for surface,reverse in [(top,False),(right,False),(bottom,True),(left,True)]:
            edge=BRepBuilderAPI_MakeEdge(surface.UIso(float(u))).Edge()
            if reverse:edge.Reverse()
            wire.Add(edge)
        if not wire.IsDone():raise ValueError('Semantic section end wire failed')
        sew.Add(BRepBuilderAPI_MakeFace(wire.Wire(),True).Face())
    sew.Perform();shape=BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(sew.SewedShape())).Solid();BRepLib.OrientClosedSolid_s(shape);checks=solid_checks(shape)
    if not checks['closed_solid']:
        from OCP.BRepCheck import BRepCheck_Analyzer
        from .occ_tools import faces_of
        from OCP.BRepTools import BRepTools
        checker=BRepCheck_Analyzer(shape);bad=[(i,BRepTools.UVBounds_s(f),[str(s) for s in checker.Result(f).Status()]) for i,f in enumerate(faces_of(shape)) if not checker.IsValid(f)]
        raise ValueError('Semantic rim strips failed closed-solid validation: '+str(checks)+' bad faces '+str(bad))
    return shape,checks












def refine_upper_sections(mesh,stations,profiles,lower_profiles=None):
    """Resolve localized rim features without changing the broad-support samples."""
    lo,hi=stations[0],stations[-1];width=float(np.median([np.ptp(p[:,1]) for p in profiles]));step=width/64.
    cache={float(x):p for x,p in zip(stations,profiles)}
    for x in np.arange(lo+step,hi,step):
        section=mesh.section([1,0,0],[float(x),0,0])
        if section is None:continue
        ps=sorted(section.discrete,key=lambda p:p[:,2].mean())
        if len(ps)==2 and ps[1][:,2].min()>ps[0][:,2].max():cache[float(x)]=ps[1]
        elif len(ps)==1 and lower_profiles is not None:
            lower_x=np.array([p[0,0] for p in lower_profiles]);lower_z=np.array([p[:,2].max() for p in lower_profiles]);upper_z=np.array([p[:,2].min() for p in profiles]);cut=.5*(np.interp(x,lower_x,lower_z)+np.interp(x,stations,upper_z));p=ps[0];out=[]
            for aa,bb in zip(p[:-1],p[1:]):
                ina=aa[2]>=cut;inb=bb[2]>=cut
                if ina:out.append(aa)
                if ina!=inb:out.append(aa+(bb-aa)*((cut-aa[2])/(bb[2]-aa[2])))
            if len(out)>3:
                clipped=np.array(out);cache[float(x)]=np.vstack([clipped,clipped[0]])
    xs=np.array(sorted(cache));return xs,[cache[x] for x in xs]



def support_quality(surfaces,profiles):
    """Sample section simplicity, cap thickness, and exact shared-join tangents."""

    from OCP.gp import gp_Pnt,gp_Vec
    top,bottom,left,right=surfaces;lo,hi,_,_=top.Bounds();knots=np.unique(np.concatenate([[support.UKnot(i) for i in range(1,support.NbUKnots()+1)] for support in surfaces]));xs=np.unique(np.r_[np.linspace(lo,hi,65),knots,(knots[:-1]+knots[1:])/2])
    invalid=[];minimum=float('inf');gap=0.;angle=0.;end_errors=[]
    def point(s,u,v):
        p=s.Value(float(u),float(v));return np.array([p.X(),p.Y(),p.Z()])
    for x in xs:
        curves=[];cap_parameters=np.unique(np.r_[np.linspace(0,1,97),top.section_parameters(x) if hasattr(top,'section_parameters') else [],bottom.section_parameters(x) if hasattr(bottom,'section_parameters') else []])
        for s in [top,right,bottom,left]:
            _,_,a,b=s.Bounds();parameters=cap_parameters if s in [top,bottom] else np.linspace(a,b,97)
            if hasattr(s,'section_parameters'):parameters=np.unique(np.r_[parameters,s.section_parameters(x)])
            curves.append(np.array([point(s,x,v) for v in parameters]))
        minimum=min(minimum,float(np.min(curves[0][:,2]-curves[2][:,2])))
        loop=np.vstack([curves[0][:-1],curves[1][:-1],curves[2][::-1][:-1],curves[3][::-1][:-1]])
        p=loop[:,1:];a=p;b=np.roll(p,-1,axis=0);r=b-a;delta=a[None,:,:]-a[:,None,:];den=r[:,None,0]*r[None,:,1]-r[:,None,1]*r[None,:,0];safe=np.where(abs(den)>1e-20,den,1.);ta=(delta[:,:,0]*r[None,:,1]-delta[:,:,1]*r[None,:,0])/safe;tb=(delta[:,:,0]*r[:,None,1]-delta[:,:,1]*r[:,None,0])/safe;cross=(abs(den)>1e-20)&(ta>1e-8)&(ta<1-1e-8)&(tb>1e-8)&(tb<1-1e-8);area=abs(np.sum(a[:,0]*b[:,1]-a[:,1]*b[:,0]))*.5
        if np.any(cross) or area<=1e-14:invalid.append(float(x))
        if x in [lo,hi]:
            p=profiles[0 if x==lo else -1][:,1:];a=p[:-1];d=np.diff(p,axis=0);q=loop[:,None,1:]-a[None,:,:];t=np.clip(np.sum(q*d[None,:,:],axis=2)/np.maximum(np.sum(d*d,axis=1),1e-30),0,1);distance=np.linalg.norm(q-t[:,:,None]*d[None,:,:],axis=2);end_errors.append(float(np.max(np.min(distance,axis=1))))
    join_x=list(xs[1:-1]) if any(hasattr(s,'section_parameters') for s in surfaces) else list(np.linspace(lo,hi,33)[1:-1])
    for support in surfaces:
        if hasattr(support,'parts'):
            for part in support.parts:
                a,b,_,_=part.Bounds();join_x.extend([a,(a+b)/2,b])
    for x in np.unique(join_x):
        for cap,cv,rim,rv in [(top,0,left,0),(top,1,right,0),(bottom,0,left,1),(bottom,1,right,1)]:
            gap=max(gap,float(np.linalg.norm(point(cap,x,cv)-point(rim,x,rv))))
            normals=[]
            for s,v in [(cap,cv),(rim,rv)]:
                p=gp_Pnt();du=gp_Vec();dv=gp_Vec();s.D1(float(x),float(v),p,du,dv);n=np.cross([du.X(),du.Y(),du.Z()],[dv.X(),dv.Y(),dv.Z()]);normals.append(n/np.linalg.norm(n))
            angle=max(angle,float(np.degrees(np.arccos(np.clip(abs(np.dot(*normals)),-1,1)))))
    return {'sampled_sections':len(xs),'sampled_self_intersecting_sections':invalid,'minimum_sampled_cap_thickness_mm':minimum,'shared_boundary_max_gap_mm':gap,'shared_normal_angle_max_deg':angle,'end_section_source_deviation_max_mm':end_errors,'not_a_global_self_intersection_certificate':True}





class PiecewiseSupport:
    """Same physical U domain, with exact C1 local end-support transitions."""
    def __init__(self,parts):
        self.parts=parts;self.uk=np.unique(np.concatenate([[p.UKnot(i) for i in range(1,p.NbUKnots()+1)] for p in parts]))
    def Bounds(self):
        a,_,c,d=self.parts[0].Bounds();_,b,_,_=self.parts[-1].Bounds();return a,b,c,d
    def _at(self,u):
        return next((p for p in self.parts if p.Bounds()[0]-1e-9<=u<=p.Bounds()[1]+1e-9),self.parts[-1])
    def Value(self,u,v):return self._at(u).Value(u,v)
    def D1(self,u,v,p,du,dv):return self._at(u).D1(u,v,p,du,dv)
    def UIso(self,u):return self._at(u).UIso(u)
    def NbUKnots(self):return len(self.uk)
    def UKnot(self,i):return self.uk[i-1]


def _surface_arrays(surface):
    ku=np.repeat([surface.UKnot(i) for i in range(1,surface.NbUKnots()+1)],[surface.UMultiplicity(i) for i in range(1,surface.NbUKnots()+1)])
    kv=np.repeat([surface.VKnot(i) for i in range(1,surface.NbVKnots()+1)],[surface.VMultiplicity(i) for i in range(1,surface.NbVKnots()+1)])
    p=np.array([[[surface.Pole(i,j).X(),surface.Pole(i,j).Y(),surface.Pole(i,j).Z()] for j in range(1,surface.NbVPoles()+1)] for i in range(1,surface.NbUPoles()+1)])
    return p,ku,kv


def local_end_supports(surfaces,profiles,bad_sections,upper=False):
    """Resolve a tight returning end rim locally, preserving middle supports.

    Source-arc PCHIP curves prevent component overshoot at the extreme section.
    Cubic Hermite transition patches meet the unchanged middle supports C1.
    """
    from scipy.interpolate import PchipInterpolator
    from OCP.gp import gp_Pnt,gp_Vec
    lo,hi,_,_=surfaces[0].Bounds();span=hi-lo;ends=[]
    for side in [0,1]:
        values=[x for x in bad_sections if (x<lo+.01*span if side==0 else x>hi-.01*span)]
        if not values:continue
        depth=max(.25,span*.001,2*max(abs(x-(lo if side==0 else hi)) for x in values));ends.append((side,lo+depth if side==0 else hi-depth))
    if sum(len([x for x in bad_sections if x<lo+.01*span or x>hi-.01*span]) for _ in [0])!=len(bad_sections):raise ValueError('Interior rim self-crossing cannot be repaired as an end region: '+str(bad_sections))
    result=[]
    for index,surface in enumerate(surfaces):
        original,ku,kv=_surface_arrays(surface);patches=[];middle=surface.Copy();start=next((cut for side,cut in ends if side==0),lo);finish=next((cut for side,cut in ends if side==1),hi);_,_,v0,v1=middle.Bounds();middle.Segment(start,finish,v0,v1)
        for side,cut in ends:
            end=lo if side==0 else hi;h=abs(end-cut);edgecurve=surface.UIso(end)
            if index>=2:
                rimside=index-2;p=surface.Value(end,0.);arc,_=outer_arc(profiles[0 if side==0 else -1],p.Y(),rimside,count=129,anchor=upper)
                values=np.linspace(0,1,len(arc));a=surface.Value(end,0.);b=surface.Value(end,1.);arc[0]=[a.X(),a.Y(),a.Z()];arc[-1]=[b.X(),b.Y(),b.Z()]
                interpolation=PchipInterpolator(values,arc,axis=0);derivative=interpolation(values,1)
                for i,v in [(0,0.),(-1,1.)]:
                    p=gp_Pnt();du=gp_Vec();dv=gp_Vec();surface.D1(end,v,p,du,dv);derivative[i]=[dv.X(),dv.Y(),dv.Z()]
                control=[]
                for i,dt in enumerate(np.diff(values)):
                    bez=[arc[i],arc[i]+derivative[i]*dt/3,arc[i+1]-derivative[i+1]*dt/3,arc[i+1]];control.extend(bez if i==0 else bez[1:])
                knots=np.r_[[0.]*4,np.repeat(values[1:-1],3),[1.]*4];edgecurve=_occ(np.repeat(np.array(control)[None,:,:],4,axis=0),np.r_[[0.]*4,[1.]*4],knots).UIso(0.)
            atcut=(_basis([cut],ku,3)@original.reshape(len(original),-1)).reshape(-1,3);deriv=(_basis([cut],ku,3,1)@original.reshape(len(original),-1)).reshape(-1,3)
            curve=_occ(np.repeat(atcut[None,:,:],4,axis=0),np.r_[[0.]*4,[1.]*4],kv).UIso(0.);dc=_occ(np.repeat(deriv[None,:,:],4,axis=0),np.r_[[0.]*4,[1.]*4],kv).UIso(0.)
            mult={}
            for c in [edgecurve,curve,dc]:
                for i in range(1,c.NbKnots()+1):mult[c.Knot(i)]=max(mult.get(c.Knot(i),0),c.Multiplicity(i))
            for c in [edgecurve,curve,dc]:
                for knot,n in sorted(mult.items()):c.InsertKnot(float(knot),int(n),1e-12,False)
            def poles(c):return np.array([[c.Pole(i).X(),c.Pole(i).Y(),c.Pole(i).Z()] for i in range(1,c.NbPoles()+1)])
            e,c,d=poles(edgecurve),poles(curve),poles(dc);step=np.tile([h/3,0,0],(len(e),1))
            net=np.stack([e,e+step,c-h*d/3,c]) if side==0 else np.stack([c,c+h*d/3,e-step,e])
            vknots=np.repeat([curve.Knot(i) for i in range(1,curve.NbKnots()+1)],[curve.Multiplicity(i) for i in range(1,curve.NbKnots()+1)])
            patch=_occ(net,np.r_[[min(end,cut)]*4,[max(end,cut)]*4],vknots);patches.append((side,patch))
        result.append(PiecewiseSupport([p for side,p in patches if side==0]+[middle]+[p for side,p in patches if side==1]))
    return result,{'method':'local source-arc PCHIP at extreme section, cubic Hermite transition to unchanged middle supports','end_transition_ranges_mm':[[lo,cut] if side==0 else [cut,hi] for side,cut in ends],'shared_transition_continuity':'C1 exact value and longitudinal first derivative'}



