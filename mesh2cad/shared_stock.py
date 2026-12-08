"""Private, source-bounded orthogonal stock supports and tangent generators.

Adapted from residual-export-audit-v2/{orthogonal,tangent,sourceframe}.py.
No reference CAD or evaluation artifacts are read by this runtime module.
"""
import copy
import numpy as np
from . import fit


def _orthogonal(mesh,regions,tolerance,base):
    # The scope is adjacent orthogonal cylindrical bore/round directions with planar terminals.
    # Evaluate every constraint on the original vertices against the original tolerance.
    if set(r.kind for r in regions)!={'plane','cylinder'}:return base(mesh,regions,tolerance)
    points=np.asarray(mesh.vertices)
    idx=[np.unique(np.asarray(mesh.faces)[r.tris]) for r in regions]
    areas=[np.asarray(mesh.area_faces)[r.tris].sum() for r in regions]
    span=[np.linalg.norm(np.ptp(points[ii],axis=0)) for ii in idx]
    cyl=sorted((i for i,r in enumerate(regions) if r.kind=='cylinder'),key=lambda i:-areas[i])
    frames=[]
    for i in cyl:
        axis=regions[i].prim.a
        if any(np.linalg.norm(np.cross(axis,a))*span[i]<=tolerance for a in frames):continue
        if len(frames)!=0 and (len(frames)>1 or abs(axis@frames[0])*span[i]>tolerance):return base(mesh,regions,tolerance)
        if frames:axis=fit.unit(axis-frames[0]*(axis@frames[0]))
        frames.append(axis)
    if len(frames)!=2:return base(mesh,regions,tolerance)
    frames.append(fit.unit(np.cross(*frames)))
    proposed=copy.deepcopy(regions);evidence=[]
    for i,r in enumerate(regions):
        old=r.prim
        axis=old.a if r.kind=='cylinder' else old.n
        new_axis=max(frames,key=lambda a:abs(a@axis))
        if np.linalg.norm(np.cross(new_axis,axis))*span[i]>tolerance:return base(mesh,regions,tolerance)
        if new_axis@axis<0:new_axis=-new_axis
        q=points[idx[i]]
        if r.kind=='plane':new=fit.Plane(old.o.copy(),new_axis)
        else:
            offset=q-old.o;radial=offset-(offset@new_axis)[:,None]*new_axis
            new=fit.Cylinder(old.o.copy(),new_axis,np.linalg.norm(radial,axis=1).mean())
        before=abs(old.dist(q)).max();after=abs(new.dist(q)).max();shift=abs(new.dist(q)-old.dist(q)).max()
        if max(before,after,shift)>tolerance:return base(mesh,regions,tolerance)
        evidence.append(dict(region=i,original_parameters=old.params(),refit_parameters=new.params(),
            original_max_vertex_residual_mm=float(before),refit_max_vertex_residual_mm=float(after),
            max_signed_support_distance_change_mm=float(shift)))
        proposed[i].prim=new
    out,vertices,report=base(mesh,proposed,tolerance)
    effective=[float(abs(r.prim.dist(points[ii])-o.prim.dist(points[ii])).max()) for o,r,ii in zip(regions,out,idx)]
    if max(effective)>tolerance:return base(mesh,regions,tolerance)
    report['orthogonal_stock_frame']={'input_only':True,'basis':np.asarray(frames).tolist(),'fit_per_region':evidence,'max_effective_change':max(effective)}
    return out,vertices,report


def couple_stock_supports(mesh,regions,tolerance,base):
    out,vertices,report=_orthogonal(mesh,regions,tolerance,base)
    if 'orthogonal_stock_frame' not in report:return out,vertices,report
    original=np.asarray(mesh.vertices);indices=[np.unique(np.asarray(mesh.faces)[r.tris]) for r in regions]
    candidate=copy.deepcopy(out);construction=vertices.copy();rows=[]
    for i,r in enumerate(out):
        if r.kind!='cylinder':continue
        cylinder=r.prim;ii=indices[i];planes=[];caps=[]
        for j,other in enumerate(out):
            if other.kind!='plane':continue
            plane=other.prim;shared=np.intersect1d(ii,indices[j])
            if len(shared)<2:continue
            if np.linalg.norm(np.cross(cylinder.a,plane.n))<=1e-12:
                caps.append((plane,shared));continue
            h=float(plane.n@(cylinder.o-plane.o));sign=np.sign(h)
            if abs(cylinder.a@plane.n)>1e-12 or abs(abs(h)-cylinder.R)>tolerance:continue
            gen=cylinder.o-h*plane.n;rel=original[shared]-gen
            if np.linalg.norm(rel-(rel@cylinder.a)[:,None]*cylinder.a,axis=1).max()>tolerance:continue
            planes.append((j,plane,shared,sign,h))
        if len(planes)!=2:continue
        a=np.asarray([pl.n for j,pl,shared,sign,h in planes]);rhs=np.asarray([sign*cylinder.R-h for j,pl,shared,sign,h in planes])
        if np.linalg.matrix_rank(a,tol=1e-8)!=2:continue
        delta=np.linalg.lstsq(a,rhs,rcond=None)[0];new=fit.Cylinder(cylinder.o+delta,cylinder.a,cylinder.R)
        source=original[ii];before=abs(regions[i].prim.dist(source)).max();after=abs(new.dist(source)).max()
        if max(np.linalg.norm(delta),before,after,abs(new.dist(source)-regions[i].prim.dist(source)).max())>tolerance:continue
        fixed={}
        for pl,shared in caps:
            z=(pl.n@(pl.o-new.o))/(pl.n@new.a)
            center=new.o+z*new.a;rel=original[shared]-center;rel-=np.outer(rel@new.a,new.a)
            for k,value in zip(shared,center+new.R*fit.unit(rel)):fixed[int(k)]=value
        for j,plane,shared,sign,h in planes:
            gen=new.o-sign*new.R*plane.n
            for k in shared:
                z=(original[k]-gen)@new.a
                for pl,cap_ids in caps:
                    if k in cap_ids:z=(pl.n@(pl.o-gen))/(pl.n@new.a)
                fixed[int(k)]=gen+z*new.a
        move=max(np.linalg.norm(value-original[k]) for k,value in fixed.items())
        if move>tolerance:continue
        candidate[i].prim=new
        for k,value in fixed.items():construction[k]=value
        rows.append(dict(cylinder=i,planes=[j for j,pl,shared,sign,h in planes],source_residual_before=before,source_residual_after=after,max_vertex_movement=move,center_shift=np.linalg.norm(delta)))
    if not rows:return base(mesh,regions,tolerance)
    report['stock_tangent_generators']=rows
    # Check the cumulative changes against the original supports and vertices.
    # This also bounds support changes over triangle interiors, where vertex-only
    # fits could otherwise hide a direction change.
    effective=[]
    for old,new in zip(regions,candidate):
        triangles=np.asarray(mesh.triangles)[old.tris]
        samples=np.concatenate([triangles.reshape(-1,3),triangles.mean(1),
            ((triangles+np.roll(triangles,1,axis=1))/2).reshape(-1,3)])
        effective.append(float(np.max(np.abs(new.prim.dist(samples)-old.prim.dist(samples)))))
    residual=max(float(np.max(np.abs(region.prim.dist(construction[index]))))
                 for region,index in zip(candidate,indices))
    movement=float(np.max(np.linalg.norm(construction-original,axis=1)))
    if not np.isfinite(residual) or residual>tolerance or not np.isfinite(effective).all() or max(effective,default=0.)>tolerance or movement>tolerance:
        return base(mesh,regions,tolerance)
    report['max_construction_support_residual_mm']=residual
    report['max_construction_vertex_displacement_mm']=movement
    report['orthogonal_stock_frame']['max_sampled_support_change_mm']=max(effective,default=0.)
    report['orthogonal_stock_frame']['source_only']=True
    # A supported transverse family supplies a rigid-motion-equivariant seam.
    # Restrict it to stock with actual two-plane tangent round evidence.
    if rows:report['stock_seam_basis']=report['orthogonal_stock_frame']['basis'][:2]
    return candidate,construction,report
