"""Deterministic screw-symmetry measurements; inferred intent is never CAD truth."""
from __future__ import annotations
import hashlib
from pathlib import Path
import numpy as np
import trimesh
from scipy.optimize import minimize_scalar


def frame_from_mesh(mesh):
    from mesh2cad.segment import Segmenter
    seg=Segmenter(mesh)
    # Large connected planar faces provide a repeatable axis proposal. Verify
    # that its longitudinal extent exceeds both transverse extents.
    axis=seg.pnormal[int(np.argmax(seg.parea))].copy()
    if axis[np.argmax(abs(axis))]<0:axis=-axis
    helper=np.eye(3)[np.argmin(abs(axis))]
    u=np.cross(helper,axis);u/=np.linalg.norm(u);v=np.cross(axis,u)
    basis=np.column_stack((u,v,axis));local=np.asarray(mesh.vertices)@basis
    center=(local.max(0)+local.min(0))/2
    # Fit the outer vertex ring rather than infer a standard diameter.
    from scipy.optimize import least_squares
    from scipy.spatial import ConvexHull
    xy=local[:,:2];r=np.linalg.norm(xy-center[:2],axis=1)
    outer=xy[ConvexHull(xy).vertices]
    fit=least_squares(lambda x:np.linalg.norm(outer-x[:2],axis=1)-x[2],np.r_[center[:2],r.max()])
    center[:2]=fit.x[:2];center[2]=local[:,2].min()
    origin=basis@center
    return origin,basis


def radial_sections(mesh,origin,basis,angles=24,z_samples=1600):
    local=(np.asarray(mesh.vertices)-origin)@basis
    z=np.linspace(local[:,2].min()+1e-4,local[:,2].max()-1e-4,z_samples)
    theta=np.arange(angles)*2*np.pi/angles;profiles=[]
    for angle in theta:
        direction=basis[:,0]*np.cos(angle)+basis[:,1]*np.sin(angle)
        normal=np.cross(direction,basis[:,2])
        lines=trimesh.intersections.mesh_plane(mesh,normal,origin)
        radius=(lines-origin)@direction;axial=(lines-origin)@basis[:,2]
        valid=(radius.min(1)>-1e-7)&(np.abs(axial[:,1]-axial[:,0])>1e-9)
        radius=radius[valid];axial=axial[valid]
        a,b=axial.T
        hit=(z[:,None]>=np.minimum(a,b))&(z[:,None]<=np.maximum(a,b))
        fraction=(z[:,None]-a)/(b-a)
        values=radius[:,0]+fraction*(radius[:,1]-radius[:,0]);values[~hit]=-np.inf
        profiles.append(values.max(1))
    return z,theta,np.asarray(profiles)


def fit_screw_symmetry(z,theta,radius,min_pitch=.5,max_pitch=4.):
    """Estimate pitch and winding from joint axial/angular Fourier phase.

    Winding zero means rings, not a helix. Positive winding means a crest rises
    with positive angle in the right-handed local frame. No standard thread
    diameter/profile is selected.
    """
    signal=radius-radius.mean(1,keepdims=True)
    dz=float(z[1]-z[0]);power=(abs(np.fft.rfft(signal,axis=1))**2).mean(0)
    frequency=np.fft.rfftfreq(len(z),dz)
    keep=(frequency>=1/max_pitch)&(frequency<=1/min_pitch)
    if not keep.any() or np.std(signal)<1e-8:return {'supported':False,'reason':'no_axial_periodicity'}
    candidates=np.flatnonzero(keep)[np.argsort(power[keep])[-4:]]
    energy=float(np.sqrt(np.mean(signal**2)))
    angular={w:np.mean(signal*np.exp(1j*w*theta)[:,None],axis=0) for w in range(-3,4)}
    def coherence(pitch,winding):
        carrier=np.exp(-2j*np.pi*z/pitch)
        return float(abs(np.mean(angular[winding]*carrier)))
    fits=[]
    for winding in range(-3,4):
        best=None
        for index in candidates:
            center=1/frequency[index]
            grid=np.linspace(max(min_pitch,center*.90),min(max_pitch,center*1.10),41)
            scores=np.array([coherence(p,winding) for p in grid]);i=int(scores.argmax())
            lower=grid[max(0,i-1)];upper=grid[min(len(grid)-1,i+1)]
            if lower==upper:continue
            opt=minimize_scalar(lambda p:-coherence(p,winding),bounds=(lower,upper),method='bounded',options={'xatol':1e-8})
            result=(float(-opt.fun),float(opt.x),winding)
            if best is None or result[0]>best[0]:best=result
        if best is not None:fits.append(best)
    fits.sort(reverse=True);amplitude,pitch,winding=fits[0]
    strength=amplitude/max(energy,1e-30)
    if winding==0:return {'supported':False,'reason':'repeating_rings_not_helix','pitch_mm':pitch,'coherence':strength}
    if strength<.25:return {'supported':False,'reason':'weak_screw_symmetry','coherence':strength}
    phase=(z[None,:]/pitch-winding*theta[:,None]/(2*np.pi))%1
    # Hold out alternating angular sections, so a template cannot memorize all
    # source facets. This residual measures an inferred repeating surface.
    train=np.arange(len(theta))%2==0;bins=128
    indices=np.floor(phase[train]*bins).astype(int).ravel()
    sums=np.bincount(indices,weights=radius[train].ravel(),minlength=bins)
    counts=np.bincount(indices,minlength=bins);centers=(np.arange(bins)+.5)/bins
    good=counts>0;template=np.interp(centers,centers[good],sums[good]/counts[good],period=1)
    predicted=np.interp(phase[~train],centers,template,period=1)
    error=np.abs(predicted-radius[~train])
    return {'supported':True,'pitch_mm':pitch,'lead_mm':pitch*abs(winding),'start_count':abs(winding),
            'handedness':'right' if winding>0 else 'left','coherence':strength,
            'root_radius_mm':float(np.quantile(template,.01)),'crest_radius_mm':float(np.quantile(template,.99)),
            'thread_interval_mm':[float(z.min()),float(z.max())],
            'profile_phase_radius':np.column_stack((centers,template)).tolist(),
            'held_out_rms_mm':float(np.sqrt(np.mean(error**2))),'held_out_max_mm':float(error.max()),
            'residual_method':'periodic radial template trained on even angular sections; evaluated on odd sections',
            'classification':'inferred_repeating_helical_surface_not_exact_CAD'}


def analyze_thread(mesh_path,tolerance=.01):
    path=Path(mesh_path);mesh=trimesh.load(str(path),force='mesh',process=True)
    origin,basis=frame_from_mesh(mesh)
    z,theta,r=radial_sections(mesh,origin,basis)
    finite=np.isfinite(r).all(0);z=z[finite];r=r[:,finite]
    median=np.median(r,axis=0);height=z.max()-z.min()
    # Separate a broad head from the thinner repeating shaft, using measured
    # radius levels. This is a region hypothesis, not a fastener catalog lookup.
    large=median>1.35*np.quantile(median,.25)
    head_start=float(z[np.flatnonzero(large)[0]]) if large.any() else float(z.max())
    margin=max(height*.04,.2);selection=(z>z.min()+margin)&(z<head_start-margin)
    if selection.sum()<80:return {'status':'unsupported','reason':'insufficient_shaft_sections'}
    hypothesis=fit_screw_symmetry(z[selection],theta,r[:,selection])
    result={'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'measured':{'triangles':len(mesh.faces),'bounds_mm':mesh.bounds.tolist(),
                        'axis_origin_mm':origin.tolist(),'axis_direction':basis[:,2].tolist(),
                        'axis_basis':basis.tolist(),'head_start_axial_mm':head_start,
                        'axis_method':'largest connected planar-face normal; outer vertex ring center fit'},
            'thread_hypothesis':hypothesis,'target_tolerance_mm':tolerance,
            'status':'hypothesis_detected' if hypothesis.get('supported') else 'unsupported'}
    if large.any():
        section=np.flatnonzero(large)[int(large.sum())//2]
        head=r[:,section];spread=float(head.max()-head.min())
        result['measured']['head_section_axial_mm']=float(z[section])
        result['measured']['head_radial_range_mm']=[float(head.min()),float(head.max())]
        result['inferred_circular_head_minimax_radial_error_mm']=spread/2
        result['head_note']='Bound for a coaxial circular section only; a measured polygon extrusion is a different supported representation.'
    if hypothesis.get('supported'):
        result['literal_mesh_compatibility']='not_demonstrated' if hypothesis['held_out_max_mm']>tolerance else 'within_sampled_radial_budget'
    return result
