"""Bounded CAD contact screen with exact-surface confirmation.

The structured triangles are only search aids. Contacts are accepted as evidence
only when two distinct interior CAD parameter branches meet on exact OCP surfaces.
No triangle screen or local numerical solver is a global intersection certificate.
"""
from __future__ import annotations
import time
from pathlib import Path
import numpy as np
from .occ_tools import faces_of


def _axis_samples(adaptor,bounds,axis):
    from OCP.GeomAbs import GeomAbs_BSplineSurface
    low,high=bounds[axis*2:axis*2+2]
    if not np.isfinite([low,high]).all() or high<=low:raise ValueError('Unbounded or empty face parameter domain')
    if adaptor.GetType()==GeomAbs_BSplineSurface:
        surface=adaptor.BSpline();count=surface.NbUKnots() if axis==0 else surface.NbVKnots()
        knots=[surface.UKnot(i) if axis==0 else surface.VKnot(i) for i in range(1,count+1)]
        breaks=np.unique([low,*[value for value in knots if low<value<high],high])
        return np.sort(np.r_[breaks,(breaks[:-1]+breaks[1:])/2])
    return np.linspace(low,high,25)


def _grid(shape,max_triangles,deadline):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.gp import gp_Pnt
    faces=faces_of(shape)
    if not faces or len(faces)>128:raise ValueError('Contact screen supports 1–128 CAD faces')
    plans=[];estimate=0;planar={}
    for fi,face in enumerate(faces):
        adaptor=BRepAdaptor_Surface(face);bounds=BRepTools.UVBounds_s(face)
        u=_axis_samples(adaptor,bounds,0);v=_axis_samples(adaptor,bounds,1)
        if adaptor.GetType()==GeomAbs_Plane:
            # A planar UV rectangle can extend far outside its actual trim and
            # intersect thousands of unrelated wall cells. Reuse OCCT's trimmed
            # face triangulation; its triangle interiors lie on the exact plane.
            from .surface_proxy import surface_proxy
            points,local,_,uv,*_=surface_proxy(face,.025,angular_deflection=.2)
            planar[fi]=(points,local,uv);estimate+=len(local)
        else:estimate+=2*(len(u)-1)*(len(v)-1)
        plans.append((adaptor,bounds,u,v))
        if time.monotonic()>deadline:raise TimeoutError('Contact grid time budget exceeded')
    if estimate>max_triangles:raise ValueError(f'Structured grid requires {estimate:,} triangles; budget is {max_triangles:,}')
    vertices=[];parameters=[];triangles=[];labels=[];facts=[];offset=0
    for fi,(adaptor,bounds,u,v) in enumerate(plans):
        if fi in planar:points,local,uv=planar[fi]
        else:
            points=np.empty((len(u)*len(v),3));uv=np.array([(a,b) for a in u for b in v]);p=gp_Pnt()
            for i,(a,b) in enumerate(uv):
                if i%512==0 and time.monotonic()>deadline:raise TimeoutError('Contact grid time budget exceeded')
                adaptor.D0(float(a),float(b),p);points[i]=p.Coord()
            row=np.arange(len(u)-1)[:,None]*len(v)+np.arange(len(v)-1)[None,:];a=row.ravel();b=a+len(v);c=b+1;d=a+1
            local=np.vstack((np.column_stack((a,b,c)),np.column_stack((a,c,d))))
        if not np.isfinite(points).all():raise ValueError('Non-finite CAD surface evaluation')
        area=np.linalg.norm(np.cross(points[local[:,1]]-points[local[:,0]],points[local[:,2]]-points[local[:,0]]),axis=1)
        keep=area>max(1e-20,float(np.linalg.norm(np.ptp(points,axis=0)))**2*1e-20)
        local=local[keep];vertices.append(points);parameters.append(uv);triangles.append(local+offset);labels.extend([fi]*len(local));offset+=len(points)
        facts.append({'face':fi,'u_samples':None if fi in planar else len(u),'v_samples':None if fi in planar else len(v),
                      'method':'trimmed_planar_face' if fi in planar else 'knot_aware_uv_grid',
                      'triangles':len(local),'collapsed_proxy_triangles_omitted':int((~keep).sum())})
    return faces,plans,np.vstack(vertices),np.vstack(parameters),np.vstack(triangles),np.asarray(labels),facts


def _coplanar_point(first,second,tolerance):
    normal=np.cross(first[1]-first[0],first[2]-first[0]);drop=int(np.argmax(abs(normal)))
    a=np.delete(first,drop,axis=1);b=np.delete(second,drop,axis=1)
    cross=lambda x,y:x[0]*y[1]-x[1]*y[0]
    sign=1 if cross(b[1]-b[0],b[2]-b[0])>=0 else -1;polygon=list(a)
    for i in range(3):
        edge=b[(i+1)%3]-b[i];old=polygon;polygon=[]
        if not old:return None
        previous=old[-1];before=sign*cross(edge,previous-b[i])
        for point in old:
            after=sign*cross(edge,point-b[i])
            if (before>=0)!=(after>=0):polygon.append(previous+(point-previous)*before/(before-after))
            if after>=0:polygon.append(point)
            previous=point;before=after
    if len(polygon)<3:return None
    polygon=np.asarray(polygon);area=abs(np.sum(polygon[:,0]*np.roll(polygon[:,1],-1)-polygon[:,1]*np.roll(polygon[:,0],-1)))*.5
    if area<=tolerance*tolerance:return None
    flat=polygon.mean(0);result=np.empty(3);result[np.arange(3)!=drop]=flat
    result[drop]=first[0,drop]-np.dot(normal[np.arange(3)!=drop],flat-first[0,np.arange(3)!=drop])/normal[drop]
    return result


def _confirm(point,first,second,faces,plans,vertices,uv,triangles,labels,tolerance,deadline):
    import trimesh
    from scipy.optimize import least_squares
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.gp import gp_Pnt,gp_Vec,gp_Pnt2d
    from OCP.TopAbs import TopAbs_IN
    ids=[first,second];face_ids=[int(labels[i]) for i in ids];bounds=[plans[i][1] for i in face_ids];adaptors=[plans[i][0] for i in face_ids]
    bary=trimesh.triangles.points_to_barycentric(vertices[triangles[ids]],np.repeat(point[None,:],2,axis=0),method="cross")
    # A true surface intersection can align with a grid edge. Let exact face
    # trim classification distinguish those from legitimate shared seams.
    if not np.isfinite(bary).all() or np.any(bary < -1e-5):return None
    seeds=[bary[i]@uv[triangles[ids[i]]] for i in range(2)]
    spans=[np.array([b[1]-b[0],b[3]-b[2]]) for b in bounds]
    if face_ids[0]==face_ids[1] and np.linalg.norm((seeds[0]-seeds[1])/spans[0])<1e-5:return None
    def value(which,parameter):
        p=gp_Pnt();adaptors[which].D0(float(parameter[0]),float(parameter[1]),p);return np.array(p.Coord())
    def normal(which,parameter):
        p=gp_Pnt();a=gp_Vec();b=gp_Vec();adaptors[which].D1(float(parameter[0]),float(parameter[1]),p,a,b);n=np.cross(a.Coord(),b.Coord());size=np.linalg.norm(n)
        return n/size if size>1e-20 else None
    # Bound the numerical search to the nearby parameter cells. This prevents
    # unrelated global roots or convergence onto a distant periodic seam.
    lows=[];highs=[]
    for i in range(2):
        local=uv[triangles[ids[i]]];margin=np.maximum(np.ptp(local,axis=0)*2,spans[i]*1e-5)
        lows.append(np.maximum(local.min(0)-margin,[bounds[i][0],bounds[i][2]]));highs.append(np.minimum(local.max(0)+margin,[bounds[i][1],bounds[i][3]]))
    for fixed_axis in (0,1):
        if time.monotonic()>deadline:raise TimeoutError('Exact contact confirmation time budget exceeded')
        other=1-fixed_axis;fixed=float(seeds[0][fixed_axis]);x0=np.array([seeds[0][other],*seeds[1]])
        low=np.array([lows[0][other],*lows[1]]);high=np.array([highs[0][other],*highs[1]])
        if np.any(high-low<=1e-14):continue
        def parameters(x):
            p=seeds[0].copy();p[fixed_axis]=fixed;p[other]=x[0];return p,x[1:]
        def residual(x):
            a,b=parameters(x);return value(0,a)-value(1,b)
        fit=least_squares(residual,np.clip(x0,low+1e-14,high-1e-14),bounds=(low,high),xtol=1e-11,ftol=1e-11,gtol=1e-11,max_nfev=60)
        a,b=parameters(fit.x);pa,pb=value(0,a),value(1,b);gap=float(np.linalg.norm(pa-pb))
        if gap>tolerance:continue
        separation=float(np.linalg.norm((a-b)/spans[0])) if face_ids[0]==face_ids[1] else None
        if separation is not None and separation<1e-5:continue
        if any(BRepClass_FaceClassifier(faces[face_ids[i]],gp_Pnt2d(*parameter),tolerance).State()!=TopAbs_IN for i,parameter in enumerate((a,b))):continue
        na,nb=normal(0,a),normal(1,b)
        if na is None or nb is None:continue
        angle=float(np.degrees(np.arccos(np.clip(abs(na@nb),0,1))))
        return {'face_indices':face_ids,'point_mm':((pa+pb)/2).tolist(),'first_uv':a.tolist(),'second_uv':b.tolist(),
                'surface_gap_mm':gap,'normal_crossing_angle_deg':angle,'both_inside_trim':True,
                'normalized_uv_separation':separation,'kind':'transverse_intersection' if angle>1e-3 else 'coincident_or_tangential_contact'}
    return None


def check_surface_contacts(shape,report_path=None,*,max_triangles=300000,time_limit=20.0):
    """Return a bounded screen and exact-surface contact evidence, never a proof."""
    started=time.monotonic();deadline=started+time_limit
    report={'status':'inconclusive','passed':False,'complete':False,'confirmed_contacts':[],
            'method':'Knot-aware structured UV grid and trimmed planar triangulation; VTK broad phase, libigl triangle predicates and exact OCP parameter-branch root confirmation.',
            'limits':{'max_triangles':max_triangles,'time_limit_seconds':time_limit},
            'limitations':['Finite grid screening can miss contacts between sampled cells.','Exact OCP evaluations with local floating-point root solving are numerical evidence, not an exhaustive algebraic certificate.','Contacts only at trims or shared seams are excluded from the strict interior-contact result.']}
    try:
        import igl
        from vtkmodules.vtkCommonCore import vtkPoints,vtkIdList
        from vtkmodules.vtkCommonDataModel import vtkCellArray,vtkPolyData,vtkStaticCellLocator
        from vtkmodules.util.numpy_support import numpy_to_vtk,numpy_to_vtkIdTypeArray
        faces,plans,vertices,uv,triangles,labels,facts=_grid(shape,max_triangles,deadline)
        report.update(cad_faces=len(faces),proxy_triangles=len(triangles),grid=facts)
        scale=float(np.linalg.norm(np.ptp(vertices,axis=0)));tolerance=max(1e-8,scale*1e-8);report['confirmation_tolerance_mm']=tolerance
        tri=vertices[triangles];boxes=np.column_stack((tri.min(1),tri.max(1)))
        points=vtkPoints();points.SetData(numpy_to_vtk(vertices,deep=True));cells=vtkCellArray();cells.SetCells(len(triangles),numpy_to_vtkIdTypeArray(np.column_stack((np.full(len(triangles),3,dtype=np.int64),triangles)).ravel(),deep=True))
        poly=vtkPolyData();poly.SetPoints(points);poly.SetPolys(cells);locator=vtkStaticCellLocator();locator.SetDataSet(poly);locator.BuildLocator()
        tested=0;proxy_hits=0;confirmed=[];done=True;pair_counts={}
        from OCP.GeomAbs import GeomAbs_Plane
        planar_faces={i for i,p in enumerate(plans) if p[0].GetType()==GeomAbs_Plane}
        for i,bounds in enumerate(boxes):
            if i%256==0 and time.monotonic()>deadline:raise TimeoutError('Contact broad-phase time budget exceeded')
            nearby=vtkIdList();locator.FindCellsWithinBounds(bounds[[0,3,1,4,2,5]],nearby)
            candidates=np.fromiter((nearby.GetId(n) for n in range(nearby.GetNumberOfIds())),dtype=np.int64);candidates=candidates[candidates>i]
            if len(candidates):
                b=boxes[candidates];candidates=candidates[np.all(b[:,:3]<=bounds[3:],axis=1)&np.all(b[:,3:]>=bounds[:3],axis=1)]
                candidates=candidates[~np.any(triangles[candidates,:,None]==triangles[i][None,None,:],axis=(1,2))]
            for j in candidates:
                j=int(j)
                if labels[i]==labels[j] and int(labels[i]) in planar_faces:continue
                tested+=1
                report['tested_bbox_pairs']=tested
                if tested%512==0 and time.monotonic()>deadline:raise TimeoutError('Contact narrow-phase time budget exceeded')
                hit,coplanar,a,b=igl.tri_tri_intersection_test_3d(*(p.reshape(1,3) for p in [*tri[i],*tri[j]]))
                if not hit:continue
                if coplanar:point=_coplanar_point(tri[i],tri[j],tolerance)
                else:
                    a=np.asarray(a).reshape(3);b=np.asarray(b).reshape(3)
                    point=(a+b)/2 if np.isfinite([a,b]).all() and np.linalg.norm(a-b)>tolerance else None
                if point is None:continue
                proxy_hits+=1;key=f'{int(labels[i])}/{int(labels[j])}';pair_counts[key]=pair_counts.get(key,0)+1
                report.update(proxy_candidates=proxy_hits,proxy_candidates_by_face_pair=pair_counts)
                contact=_confirm(point,i,j,faces,plans,vertices,uv,triangles,labels,tolerance,deadline)
                if contact:
                    contact['proxy_triangles']=[i,j];confirmed.append(contact);done=False;break
                if proxy_hits>2000:raise TimeoutError('Contact confirmation candidate budget exceeded')
            if confirmed:break
        report.update(tested_bbox_pairs=tested,proxy_candidates=proxy_hits,confirmed_contacts=confirmed,
                      status='confirmed_contact' if confirmed else 'no_contacts_detected',passed=not confirmed,complete=done)
    except (Exception,) as error:report['reason']=str(error)
    report['seconds']=time.monotonic()-started
    if report_path is not None:
        from converter_app.atomic_json import write_json_atomic
        path=Path(report_path);path.parent.mkdir(parents=True,exist_ok=True)
        write_json_atomic(path,report)
    return report
