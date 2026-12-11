"""Bounded source-conforming analytic trims with shared exact OCCT curves.

Adapted from Meshmelt's local analytic builder and radial_stitch geometry.
No source/reference files, learned models, or external runtime dependencies.
All surfaces retain numerical edge tolerance; final acceptance is independent.
"""
import math,numpy as np
from OCP.gp import gp_Pnt,gp_Dir,gp_Ax3,gp_Pnt2d,gp_Dir2d
from OCP.Geom import Geom_ConicalSurface,Geom_CylindricalSurface
from OCP.Geom2d import Geom2d_Line
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeVertex,BRepBuilderAPI_MakeWire
from OCP.BRep import BRep_Builder
from OCP.BRepLib import BRepLib
from OCP.TopoDS import TopoDS,TopoDS_Face
from OCP.BRepCheck import BRepCheck_Analyzer
from mesh2cad.freeform import _boundary_loops
from mesh2cad.fit import perp_basis

def conical_ring(mesh,region,max_motion=.005,shared_edges=None,shared_vertices=None,support=None):
 pr=region.prim;axis=np.asarray(pr.a);x,y=perp_basis(axis);apex=np.asarray(pr.apex if region.kind=="cone" else pr.o);alpha=pr.alpha if region.kind=="cone" else None
 ax=gp_Ax3(gp_Pnt(*apex),gp_Dir(*axis),gp_Dir(*x));surf=Geom_ConicalSurface(ax,alpha,0.) if region.kind=="cone" else Geom_CylindricalSurface(ax,pr.R)
 if support is not None:surf=support
 loops=_boundary_loops(mesh.faces[region.tris]);rings=[];holes=[]

 for ids in loops:
  ids=np.asarray(ids);p=mesh.vertices[ids]-apex;u=np.arctan2(p@y,p@x);z=p@axis;rho=np.linalg.norm(p-z[:,None]*axis,axis=1);v=z*math.cos(alpha)+rho*math.sin(alpha) if alpha is not None else z
  turns=np.angle(np.exp(1j*(np.roll(u,-1)-u)))
  if abs(turns.sum())<1e-6:
   holes.append((ids,u,v));continue
  if abs(abs(turns.sum())-2*math.pi)>1e-6:raise ValueError('Invalid loop winding')
  rings.append((float(v.mean()),ids,u))
 if len(rings)!=2:raise ValueError('Requires two winding loops')
 rings.sort(key=lambda q:q[0]);vertices={};vcoord={};candidate=np.array(mesh.vertices,copy=True);prepared=[]
 for k,(v,ids,u) in enumerate(rings):
  direction=1 if k==0 else -1
  if np.sign(np.angle(np.exp(1j*(np.roll(u,-1)-u))).sum())!=direction:ids=ids[::-1];u=u[::-1]
  if k:
   shift=int(np.argmin(abs(np.angle(np.exp(1j*(u-prepared[0][2][0]))))));ids=np.roll(ids,-shift);u=np.roll(u,-shift)
  u=np.unwrap(u)
  if k:u+=2*math.pi*round((prepared[0][2][0]-u[0])/(2*math.pi))+2*math.pi
  u=np.r_[u,u[0]+direction*2*math.pi]
  for index,angle in zip(ids,u[:-1]):
   delta=mesh.vertices[index]-apex;z=float(delta@axis);rho=float(np.linalg.norm(delta-z*axis));local_v=z*math.cos(alpha)+rho*math.sin(alpha) if alpha is not None else z
   vcoord[int(index)]=local_v;point=surf.Value(float(angle),local_v);candidate[index]=point.Coord();vertices[int(index)]=(shared_vertices or {}).get(int(index)) or BRepBuilderAPI_MakeVertex(point).Vertex()
  prepared.append((v,ids,u))
 for ids,u,v in holes:
  u=np.unwrap(u);u+=2*math.pi*round(((prepared[0][2][0]+math.pi)-u.mean())/(2*math.pi))
  area=np.sum(u*np.roll(v,-1)-v*np.roll(u,-1))/2
  if area>0:ids=ids[::-1];u=u[::-1];v=v[::-1]
  if u.min()<=prepared[0][2][0] or u.max()>=prepared[0][2][-1]:raise ValueError('Hole crosses chosen periodic seam')
  for index,angle,vv in zip(ids,u,v):
   vcoord[int(index)]=float(vv);point=surf.Value(float(angle),float(vv));candidate[index]=point.Coord();vertices[int(index)]=(shared_vertices or {}).get(int(index)) or BRepBuilderAPI_MakeVertex(point).Vertex()
  prepared.append((float(v.mean()),ids,np.r_[u,u[0]]))
 motion=np.linalg.norm(candidate-mesh.vertices,axis=1)
 if motion.max()>max_motion:raise ValueError('Conical ring boundary motion exceeds budget')
 boundary=[];ring_edges=[]
 for v,ids,u in prepared:
  es=[]
  for j,index in enumerate(ids):
   nxt=int(ids[(j+1)%len(ids)]);index=int(index)
   key=tuple(sorted((index,nxt)))
   if shared_edges is not None and key in shared_edges:
    edge,first,_=shared_edges[key]
    from OCP.BRep import BRep_Tool
    from OCP.TopLoc import TopLoc_Location
    from OCP.gp import gp_Vec2d
    from OCP.GeomAPI import GeomAPI_ProjectPointOnCurve
    pc=BRep_Tool.CurveOnSurface_s(edge,surf,TopLoc_Location(),0.,0.).Copy();curve=BRep_Tool.Curve_s(edge,0.,0.);param=BRep_Tool.Parameter_s(vertices[index],edge);pc.Translate(gp_Vec2d(2*math.pi*round((u[j]-pc.Value(param).X())/(2*math.pi)),0.));BRep_Builder().UpdateEdge(edge,pc,surf,TopLoc_Location(),BRep_Tool.Tolerance_s(edge))
    if first!=index:edge=TopoDS.Edge_s(edge.Reversed())
    es.append(edge);boundary.append((edge,index,nxt));continue
   from OCP.Geom2dAPI import Geom2dAPI_Interpolate
   from OCP.TColgp import TColgp_HArray1OfPnt2d
   from OCP.TColStd import TColStd_HArray1OfReal
   ts=np.linspace(0.,1.,21);points=(1-ts[:,None])*mesh.vertices[index]+ts[:,None]*mesh.vertices[nxt]-apex
   zs=points@axis;rs=np.linalg.norm(points-zs[:,None]*axis,axis=1);us=np.unwrap(np.arctan2(points@y,points@x));us+=2*math.pi*round((u[j]-us[0])/(2*math.pi));vs=zs*math.cos(alpha)+rs*math.sin(alpha) if alpha is not None else zs
   arr=TColgp_HArray1OfPnt2d(1,len(ts));params=TColStd_HArray1OfReal(1,len(ts))
   for k,(t,uu,vv) in enumerate(zip(ts,us,vs),1):arr.SetValue(k,gp_Pnt2d(float(uu),float(vv)));params.SetValue(k,float(t))
   interp=Geom2dAPI_Interpolate(arr,params,False,1e-12);interp.Perform()
   if not interp.IsDone():raise ValueError('Source chord projection interpolation failed')
   curve=interp.Curve();maker=BRepBuilderAPI_MakeEdge(curve,surf,vertices[index],vertices[nxt],0.,1.)
   if not maker.IsDone():raise ValueError('Conical arc edge construction failed')
   edge=maker.Edge()
   if not BRepLib.BuildCurve3d_s(edge,1e-8):raise ValueError('Conical arc 3D curve failed')
   es.append(edge);boundary.append((edge,index,nxt))
  ring_edges.append(es)
 vi,ii,ui=prepared[0];vo,io,uo=prepared[1];vi=vcoord[int(ii[0])];vo=vcoord[int(io[0])];delta=np.array([uo[0]-ui[-1],vo-vi]);length=float(np.linalg.norm(delta));d=gp_Dir2d(*delta)
 high=Geom2d_Line(gp_Pnt2d(float(ui[-1]),vi),d);low=Geom2d_Line(gp_Pnt2d(float(ui[0]),vi),d)
 seam=BRepBuilderAPI_MakeEdge(high,surf,vertices[int(ii[0])],vertices[int(io[0])],0.,length).Edge();BRepLib.BuildCurve3d_s(seam,1e-8)
 face=TopoDS_Face();builder=BRep_Builder();builder.MakeFace(face,surf,1e-8);builder.UpdateEdge(seam,high,low,face,1e-8);builder.Range(seam,face,0.,length)
 wire=BRepBuilderAPI_MakeWire()
 for edge in ring_edges[0]:wire.Add(edge)
 wire.Add(seam)
 for edge in ring_edges[1]:wire.Add(edge)
 wire.Add(TopoDS.Edge_s(seam.Reversed()))
 if not wire.IsDone():raise ValueError('Conical annulus wire failed')
 builder.Add(face,wire.Wire())
 for edges in ring_edges[2:]:
  holewire=BRepBuilderAPI_MakeWire()
  for edge in edges:holewire.Add(edge)
  if not holewire.IsDone():raise ValueError('Hole wire failed')
  builder.Add(face,holewire.Wire())
 if not BRepCheck_Analyzer(face,True,False,True).IsValid():
  raise ValueError('Exact conical annulus BRep validity failed')
 point=mesh.triangles_center[region.tris[0]]-apex;rad=point-(point@axis)*axis;rad/=np.linalg.norm(rad);normal=rad if alpha is None else rad*math.cos(alpha)-axis*math.sin(alpha)
 if normal@mesh.face_normals[region.tris[0]]<0:face.Reverse()
 return face,boundary,candidate,{'source_triangles_replaced':len(region.tris),'source_area_mm2':float(mesh.area_faces[region.tris].sum()),'boundary_edges':len(boundary),'boundary_vertices_moved':int(np.count_nonzero(motion)),'max_boundary_motion_mm':float(motion.max()),'surface_kind':region.kind,'trim_method':'source chord projected onto source-derived analytic support','exact_valid':True}


import math,numpy as np
from OCP.gp import gp_Pnt,gp_Dir,gp_Ax3,gp_Pnt2d
from OCP.Geom import Geom_Plane,Geom_CylindricalSurface,Geom_ConicalSurface,Geom_ToroidalSurface,Geom_SphericalSurface
from OCP.Geom2dAPI import Geom2dAPI_Interpolate
from OCP.TColgp import TColgp_HArray1OfPnt2d
from OCP.TColStd import TColStd_HArray1OfReal
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeVertex,BRepBuilderAPI_MakeWire
from OCP.BRep import BRep_Builder
from OCP.BRepLib import BRepLib
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.TopoDS import TopoDS,TopoDS_Face
from OCP.GProp import GProp_GProps
from OCP.BRepGProp import BRepGProp
from OCP.gp import gp_Vec
from mesh2cad.freeform import _boundary_loops
from mesh2cad.fit import perp_basis

def analytic_patch(mesh,region,max_motion=.005,shared_edges=None,shared_vertices=None,support=None):
 pr=region.prim;kind=region.kind
 # Standard toroidal STEP support is a regular ring torus. Spindle/horn fits
 # otherwise export through an approximated revolution generator. Preserve
 # these source regions through the existing fallback instead of changing radii.
 if kind=='torus' and pr.R<=pr.r:raise ValueError('Non-ring torus has no regular standard toroidal STEP support; preserve source patches')
 loops=_boundary_loops(mesh.faces[region.tris])
 if kind in ('cone','cylinder') and len(loops)==2:return conical_ring(mesh,region,max_motion,shared_edges,shared_vertices,support)
 if not loops:raise ValueError('No source boundary')
 if kind=='plane':origin=np.asarray(pr.o);axis=np.asarray(pr.n)
 elif kind=='sphere':origin=np.asarray(pr.c);axis=np.array([0.,0.,1.])
 elif kind=='cone':origin=np.asarray(pr.apex);axis=np.asarray(pr.a)
 elif kind=='torus':origin=np.asarray(pr.center);axis=np.asarray(pr.a)
 elif kind=='cylinder':origin=np.asarray(pr.o);axis=np.asarray(pr.a)
 else:raise ValueError('Unsupported analytic family')
 x,y=perp_basis(axis);ax=gp_Ax3(gp_Pnt(*origin),gp_Dir(*axis),gp_Dir(*x));periodic=[kind!='plane',kind=='torus']
 if kind=='plane':surf=Geom_Plane(ax)
 elif kind=='cylinder':surf=Geom_CylindricalSurface(ax,pr.R)
 elif kind=='cone':surf=Geom_ConicalSurface(ax,pr.alpha,0.)
 elif kind=='torus':surf=Geom_ToroidalSurface(ax,pr.R,pr.r)
 else:surf=Geom_SphericalSurface(ax,pr.r)
 if support is not None:surf=support
 def project(points):
  rel=np.asarray(points)-origin;xx=rel@x;yy=rel@y;z=rel@axis;rho=np.hypot(xx,yy)
  if kind=='plane':return np.c_[xx,yy]
  u=np.arctan2(yy,xx)
  if kind=='cylinder':v=z
  elif kind=='cone':v=z*math.cos(pr.alpha)+rho*math.sin(pr.alpha)
  elif kind=='torus':v=np.arctan2(z,rho-pr.R)
  else:v=np.arctan2(z,rho)
  return np.c_[u,v]
 prepared=[];vertex={};positions={}
 for ids in loops:
  ids=np.asarray(ids);uv=project(mesh.vertices[ids])
  for dim,isperiodic in enumerate(periodic):
   if isperiodic:
    turns=np.angle(np.exp(1j*(np.roll(uv[:,dim],-1)-uv[:,dim])))
    if abs(turns.sum())>1e-6:raise ValueError('Periodic band or pole needs separate construction')
    uv[:,dim]=np.unwrap(uv[:,dim])
  area=float(np.sum(uv[:,0]*np.roll(uv[:,1],-1)-uv[:,1]*np.roll(uv[:,0],-1))/2)
  if abs(area)<1e-12:raise ValueError('Degenerate projected source boundary')
  prepared.append((abs(area),area,ids,uv))
 prepared.sort(key=lambda item:-item[0]);wires=[];boundary=[]
 for _,area,ids,uv in prepared:
  for dim,isperiodic in enumerate(periodic):
   if isperiodic:uv[:,dim]+=2*math.pi*round((prepared[0][3][:,dim].mean()-uv[:,dim].mean())/(2*math.pi))
  for idx,(uu,vv) in zip(ids,uv):
   p=surf.Value(float(uu),float(vv))
   if shared_vertices is not None and int(idx) in shared_vertices:
    from OCP.BRep import BRep_Tool
    old=shared_vertices[int(idx)];point=BRep_Tool.Pnt_s(old)
    if abs(float(pr.dist(np.asarray(point.Coord())[None])[0]))>1e-7:raise ValueError('Shared vertex not on support')
    positions[int(idx)]=np.asarray(point.Coord());vertex[int(idx)]=old
   else:positions[int(idx)]=np.asarray(p.Coord());vertex[int(idx)]=BRepBuilderAPI_MakeVertex(p).Vertex()
  wire=BRepBuilderAPI_MakeWire()
  for j,index in enumerate(ids):
   index=int(index);nxt=int(ids[(j+1)%len(ids)])
   if shared_edges is not None and tuple(sorted((index,nxt))) in shared_edges:
    edge,first,_=shared_edges[tuple(sorted((index,nxt)))];edge=edge if first==index else TopoDS.Edge_s(edge.Reversed())
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    check=BRepAdaptor_Curve(edge);points=np.array([check.Value(float(t)).Coord() for t in np.linspace(check.FirstParameter(),check.LastParameter(),65)])
    if np.max(abs(pr.dist(points)))>1e-7:raise ValueError('Shared curve does not agree with analytic support')
    if kind in ('cylinder','cone'):
     from OCP.BRep import BRep_Tool
     from OCP.TopLoc import TopLoc_Location
     from OCP.gp import gp_Vec2d
     from OCP.GeomAPI import GeomAPI_ProjectPointOnCurve
     pc=BRep_Tool.CurveOnSurface_s(edge,surf,TopLoc_Location(),0.,0.).Copy();curve=BRep_Tool.Curve_s(edge,0.,0.);param=BRep_Tool.Parameter_s(vertex[index],edge);pc.Translate(gp_Vec2d(2*math.pi*round((uv[j,0]-pc.Value(param).X())/(2*math.pi)),0.));BRep_Builder().UpdateEdge(edge,pc,surf,TopLoc_Location(),BRep_Tool.Tolerance_s(edge))
    wire.Add(edge);boundary.append((edge,index,nxt));continue
   if kind=='plane':
    key=tuple(sorted((index,nxt)))
    if shared_edges is not None and key in shared_edges:
     from OCP.BRepAdaptor import BRepAdaptor_Curve
     edge,first,_=shared_edges[key];c=BRepAdaptor_Curve(edge)
     gap=max(abs((np.asarray(c.Value(float(t)).Coord())-origin)@axis) for t in np.linspace(c.FirstParameter(),c.LastParameter(),65))
     if gap>1e-7:raise ValueError('Shared curve not on planar support')
     if first!=index:edge=TopoDS.Edge_s(edge.Reversed())
    else:edge=BRepBuilderAPI_MakeEdge(vertex[index],vertex[nxt]).Edge()
   else:
    ts=np.linspace(0.,1.,21);points=(1-ts[:,None])*mesh.vertices[index]+ts[:,None]*mesh.vertices[nxt];chart=project(points)
    for dim,isperiodic in enumerate(periodic):
     if isperiodic:chart[:,dim]=np.unwrap(chart[:,dim]);chart[:,dim]+=2*math.pi*round((uv[j,dim]-chart[0,dim])/(2*math.pi))
    arr=TColgp_HArray1OfPnt2d(1,len(ts));params=TColStd_HArray1OfReal(1,len(ts))
    for k,(t,p) in enumerate(zip(ts,chart),1):arr.SetValue(k,gp_Pnt2d(*map(float,p)));params.SetValue(k,float(t))
    op=Geom2dAPI_Interpolate(arr,params,False,1e-12);op.Perform()
    if not op.IsDone():raise ValueError('Analytic source projection failed')
    edge=BRepBuilderAPI_MakeEdge(op.Curve(),surf,vertex[index],vertex[nxt],0.,1.).Edge()
    if not BRepLib.BuildCurve3d_s(edge,1e-8):raise ValueError('Analytic projected edge missing 3D support')
   wire.Add(edge);boundary.append((edge,index,nxt))
  if not wire.IsDone():raise ValueError('Analytic wire failed')
  wires.append(wire.Wire())
 motion=max(np.linalg.norm(p-mesh.vertices[i]) for i,p in positions.items())
 if motion>max_motion:raise ValueError('Analytic boundary motion exceeds budget')
 builder=BRep_Builder();face=TopoDS_Face();builder.MakeFace(face,surf,1e-8)
 for wire in wires:builder.Add(face,wire if prepared[0][1]>0 else TopoDS.Wire_s(wire.Reversed()))
 # Planes generate their pcurves deterministically from the plane itself.
 if not BRepCheck_Analyzer(face,True,False,True).IsValid():raise ValueError('Exact analytic trimmed-face validity failed')
 uv=project(mesh.triangles_center[region.tris[:1]])[0];p=gp_Pnt();du=gp_Vec();dv=gp_Vec();surf.D1(float(uv[0]),float(uv[1]),p,du,dv);normal=np.cross(du.Coord(),dv.Coord())
 if normal@mesh.face_normals[region.tris[0]]<0:face.Reverse()
 props=GProp_GProps();BRepGProp.SurfaceProperties_s(face,props);source_area=float(mesh.area_faces[region.tris].sum());ratio=props.Mass()/source_area
 if not .95<ratio<1.05:raise ValueError('Trimmed analytic patch area inconsistent with source')
 candidate=np.array(mesh.vertices,copy=True)
 for i,p in positions.items():candidate[i]=p
 return face,boundary,candidate,{'surface_kind':kind,'source_triangles_replaced':len(region.tris),'source_area_mm2':source_area,'max_boundary_motion_mm':float(motion),'area_ratio':float(ratio),'exact_valid':True,'trim_method':'source chord projection onto fitted analytic support'}
