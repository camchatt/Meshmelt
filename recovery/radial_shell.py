# Adapted from Spatial Lab scripts/reconstruct_casetop.py (worktree5320).
# Original deterministic radial Fourier/B-spline fit; no prebuilt geometry assets.
# This bounded method assumes Y-axis radial skins and preserves feature facets.
"""Fit smooth main radial skins and join source features through an exact band.
Local CadQuery/OCP/SciPy only. This is a hybrid reverse engineering operation.
Original input is immutable; failed geometry is never labelled as a valid solid.
"""
import numpy as np,cadquery as cq,time
from scipy.interpolate import BSpline
from OCP.TColgp import TColgp_Array2OfPnt
from OCP.gp import gp_Pnt,gp_Pnt2d,gp_Dir2d
from OCP.GeomAPI import GeomAPI_PointsToBSplineSurface,GeomAPI_ProjectPointOnSurf
from OCP.GeomAbs import GeomAbs_C2
from OCP.Geom2d import Geom2d_Line
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeFace
from OCP.BRepLib import BRepLib

def radius(fit,theta,y):
 b=BSpline.design_matrix(np.asarray(y).ravel(),fit['knots'],3).toarray();theta=np.asarray(theta).ravel();f=np.c_[np.ones(len(theta)),*[g(k*theta) for k in range(1,25) for g in (np.cos,np.sin)]];return np.einsum('ij,ik,jk->i',b,f,fit['coef'].reshape(b.shape[1],-1))

def boundary_loops(ids):
 edges=np.concatenate([ids[:,[0,1]],ids[:,[1,2]],ids[:,[2,0]]]);sort=np.sort(edges,axis=1);_,inv,c=np.unique(sort,axis=0,return_inverse=True,return_counts=True);edges=edges[c[inv]==1];nxt={int(a):int(b) for a,b in edges};loops=[]
 if len(nxt)!=len(edges):raise RuntimeError('nonmanifold boundary')
 while nxt:
  start=next(iter(nxt));chain=[start];cur=start
  while True:
   cur=nxt.pop(cur)
   if cur==start:break
   chain.append(cur)
  loops.append(chain)
 return loops

def fit_patch(fit,v,ids,diagnose=False,boundary_edges=None):
 pts=v[np.unique(ids)];start=time.perf_counter();low,high=fit['knots'][0],fit['knots'][-1];theta=np.arctan2(pts[:,2],pts[:,0]);theta=np.mod(theta,2*np.pi) if pts[:,2].mean()>0 else -np.mod(-theta,2*np.pi);amin,amax=theta.min()-.01,theta.max()+.01
 # z-negative uses [-pi,0], positive uses [0,pi]. Expand only to cover exact boundary.
 ys=np.linspace(low-.00001,high+.00001,65);ys=np.clip(ys,low,high);angles=np.linspace(amin,amax,129);tt,yy=np.meshgrid(angles,ys,indexing='ij');rr=radius(fit,tt,yy);xyz=np.c_[rr*np.cos(tt.ravel()),yy.ravel(),rr*np.sin(tt.ravel())].reshape(129,65,3)
 arr=TColgp_Array2OfPnt(1,129,1,65)
 for i in range(129):
  for j in range(65):arr.SetValue(i+1,j+1,gp_Pnt(*xyz[i,j]))
 surface=GeomAPI_PointsToBSplineSurface(arr,3,5,GeomAbs_C2,.0005).Surface();print('surface',time.perf_counter()-start,flush=True)
 loops=boundary_loops(ids);wires=[]
 for loop in loops:
  uv=[]
  for index in loop:
   proj=GeomAPI_ProjectPointOnSurf(gp_Pnt(*v[index]),surface);uv.append(proj.LowerDistanceParameters())
  uv=np.array(uv);area=(uv[:,0]*np.roll(uv[:,1],-1)-uv[:,1]*np.roll(uv[:,0],-1)).sum()/2;wires.append((area,uv,loop))
 wires.sort(key=lambda a:abs(a[0]),reverse=True);result=[]
 for k,(area,uv,loop) in enumerate(wires):
  if (area>0)!=(k==0):uv=uv[::-1];loop=loop[::-1]
  wire=BRepBuilderAPI_MakeWire()
  for j,(a,b) in enumerate(zip(uv,np.roll(uv,-1,axis=0))):
   delta=b-a;length=np.linalg.norm(delta)
   if length<1e-10:continue
   edge=BRepBuilderAPI_MakeEdge(Geom2d_Line(gp_Pnt2d(*a),gp_Dir2d(*delta)),surface,0,length).Edge();wire.Add(edge)
   if boundary_edges is not None:boundary_edges.append((edge,int(loop[j]),int(loop[(j+1)%len(loop)])))
  if not wire.IsDone():raise RuntimeError('wire failed')
  result.append(wire.Wire())
 face=BRepBuilderAPI_MakeFace(surface,result[0],True)
 for hole in result[1:]:face.Add(hole)
 face=face.Face();BRepLib.BuildCurves3d_s(face,1e-8);shape=cq.Face(face)
 # Match source winding by evaluating normal at a nearby source face center.
 center=v[ids[0]].mean(0);normal=np.cross(v[ids[0,1]]-v[ids[0,0]],v[ids[0,2]]-v[ids[0,0]])
 if np.dot(np.array(shape.normalAt(cq.Vector(*center)).toTuple()),normal)<0:face.Reverse()
 print('face',len(loops),'loops',len(shape.Edges()),'edges','valid',cq.Face(face).isValid(),time.perf_counter()-start,flush=True)
 if diagnose:
  from OCP.BRepCheck import BRepCheck_Analyzer
  check=BRepCheck_Analyzer(face);bad=[]
  for k,wireobj in enumerate(cq.Shape.cast(face).Wires()):
   if not check.IsValid(wireobj.wrapped):bad.extend(wires[k][2])
  return face,bad
 return face

from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from pathlib import Path
import argparse,struct,json,hashlib,datetime
def components(tri):
 e=np.sort(np.concatenate([tri[:,[0,1]],tri[:,[1,2]],tri[:,[2,0]]]),axis=1);o=np.tile(np.arange(len(tri)),3);order=np.lexsort(e.T);ee=e[order];same=np.all(ee[1:]==ee[:-1],axis=1);a=o[order[:-1][same]];b=o[order[1:][same]];n,l=connected_components(coo_matrix((np.ones(len(a)*2),(np.r_[a,b],np.r_[b,a])),shape=(len(tri),len(tri))));return l


def build_radial_shell(mesh_path,workdir,options,emit):
 out=Path(workdir);out.mkdir(parents=True,exist_ok=True)
 run_start=time.perf_counter();phase=run_start;timings={}
 emit('reconstruct_shell_fit','Fitting uploaded mesh radial skins with Fourier/B-spline surfaces')
 data=Path(mesh_path).read_bytes();source_hash=hashlib.sha256(data).hexdigest();n=struct.unpack_from('<I',data,80)[0]
 t=np.frombuffer(data,dtype=np.dtype([('n','<f4',(3,)),('v','<f4',(3,3)),('a','<u2')]),offset=84,count=n)['v'].astype(float)
 v,ids=np.unique(t.reshape(-1,3),axis=0,return_inverse=True);ids=ids.reshape(-1,3)
 norm=np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]);area=np.linalg.norm(norm,axis=1)/2;norm/=2*area[:,None]
 e=np.sort(np.concatenate([ids[:,[0,1]],ids[:,[1,2]],ids[:,[2,0]]]),axis=1);owner=np.tile(np.arange(len(t)),3);order=np.lexsort(e.T);ee=e[order];pair=np.all(ee[1:]==ee[:-1],axis=1);left=owner[order[:-1][pair]];right=owner[order[1:][pair]]
 m=np.einsum('ij,ij->i',norm[left],norm[right])>np.cos(np.deg2rad(3));a=coo_matrix((np.ones(m.sum()*2),(np.r_[left[m],right[m]],np.r_[right[m],left[m]])),shape=(len(t),len(t)));n,lab=connected_components(a);groups=np.argsort(np.bincount(lab))[-2:][::-1]
 np.savez(out/'segmentation.npz',vertices=v,ids=ids,normals=norm,area=area,labels=lab)
 timings['load_and_segment_seconds']=time.perf_counter()-phase;phase=time.perf_counter()
 for group in groups:
  vi=np.unique(ids[lab==group]);a=v[vi];theta=np.arctan2(a[:,2],a[:,0]);y=a[:,1];r=np.linalg.norm(a[:,[0,2]],axis=1);knots=np.r_[np.repeat(y.min(),4),np.arange(y.min()+1.5,y.max()-.7,1.5),np.repeat(y.max(),4)];b=BSpline.design_matrix(y,knots,3).toarray();f=np.c_[np.ones(len(y)),*[g(k*theta) for k in range(1,25) for g in (np.cos,np.sin)]];mat=np.einsum('ij,ik->ijk',b,f).reshape(len(y),-1);keep=np.ones(len(y),bool)
  for iteration in range(1):
   penalty=np.tile(.01*(1+np.r_[.1,np.repeat(np.arange(1,25),2)]**2/20),b.shape[1]);coef=np.linalg.lstsq(np.vstack([mat,np.diag(penalty)]),np.r_[r,np.zeros(len(penalty))],rcond=1e-8)[0];err=mat@coef-r;keep=abs(err)<max(.03,np.percentile(abs(err),90))
  np.savez(out/f'regularized_{group}.npz',knots=knots,coef=coef,group=group,vertices=vi,errors=err)
 timings['fit_seconds']=time.perf_counter()-phase;phase=time.perf_counter()
 cache_id=out/'source.sha256'
 if cache_id.exists() and cache_id.read_text()!=source_hash:
  raise RuntimeError('Output directory has caches for a different source; use a fresh output directory')
 cache_id.write_text(source_hash)
 s=np.load(out/'segmentation.npz');v=s['vertices'];ids=s['ids'];lab=s['labels'];taken=np.zeros(len(ids),bool);patches=[];all_boundary=[];start=time.perf_counter()
 for group in groups:
  fit=np.load(out/f'regularized_{group}.npz');allerr=np.full(len(v),np.inf);allerr[fit['vertices']]=fit['errors']
  for half in [1,-1]:
   mask=(lab==group)&np.all(v[ids,2]*half>=0,axis=1)&np.all(abs(allerr[ids])<options.fit_selection_mm,axis=1)
   for retry in range(5):
    for iteration in range(12):
     tri=ids[mask];edges=np.concatenate([tri[:,[0,1]],tri[:,[1,2]],tri[:,[2,0]]]);_,inv,c=np.unique(np.sort(edges,axis=1),axis=0,return_inverse=True,return_counts=True);boundary=edges[c[inv]==1];u,n=np.unique(boundary[:,0],return_counts=True);bad=u[n>1]
     if not len(bad):break
     mask &= ~np.any(np.isin(ids,bad),axis=1)
    selected=np.flatnonzero(mask);labels=components(ids[selected]);current=[];current_boundary=[];badall=[];skips=[]
    for part in range(labels.max()+1):
     indexes=selected[labels==part]
     if len(indexes)<20:skips.extend(indexes);continue
     face,bad=fit_patch(fit,v,ids[indexes],diagnose=True,boundary_edges=current_boundary)
     if not cq.Shape.cast(face).isValid() and not bad:raise RuntimeError('Invalid smooth patch without wire diagnosis')
     current.append(face);badall.extend(bad)
    if not badall:
     mask[skips]=False;patches.extend(current);all_boundary.extend(current_boundary);taken|=mask;break
    print('expanding uncertain boundary',group,half,len(badall),flush=True);mask &= ~np.any(np.isin(ids,np.unique(badall)),axis=1)
   else:raise RuntimeError('Could not validate fitted skin patch')
 emit('reconstruct_shell_sew','Constructing exact curved boundary triangles and sewing fitted skins to feature geometry');print('replaced',taken.sum(),'triangles',flush=True);np.save(out/'replaced_mask.npy',taken)
 from .radial_stitch import stitch
 solid,boundary_report=stitch(patches,all_boundary,v,ids,taken,options.max_deviation_mm)
 print('sewn',len(solid.Shells()),len(solid.Faces()),solid.isValid(),time.perf_counter()-start,flush=True)
 if not 1<=len(patches)<=20 or taken.sum()<.3*len(t):
  raise ValueError('Radial reconstruction did not recover a substantial smooth skin; no all-facet success is permitted')
 return solid,{'smooth_skin_faces':len(patches),'source_triangles_replaced':int(taken.sum()),'source_triangles':len(t),'source_preserved_triangles':int((~taken).sum()),'fit_selection_mm':options.fit_selection_mm,'radial_axis':'Y','fourier_harmonics':24,'timings':timings,**boundary_report}
