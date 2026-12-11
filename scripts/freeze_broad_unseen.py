"""Freeze new public heldout meshes before broad-recovery implementation/tuning."""
from pathlib import Path
import numpy as np,trimesh,cadquery as cq,json,hashlib,datetime,shutil
from scipy.spatial import Delaunay
from OCP.BRepPrimAPI import BRepPrimAPI_MakeTorus
APP=Path(__file__).resolve().parents[1];ROOT=APP.parent if APP.name=='app' else APP;OUT=APP/'fixtures/broad-unseen-2026-12-09';OUT.mkdir(exist_ok=True)
manifest=OUT/'FROZEN-MANIFEST.json'
if manifest.exists():raise FileExistsError('Frozen heldout set is immutable')
rng=np.random.default_rng(2026120917)
def cadmesh(shape):
 v,f=shape.tessellate(.035,.19);m=trimesh.Trimesh([p.toTuple() for p in v],f,process=True);trimesh.repair.fix_normals(m);return m
def rotate(mesh):
 result=mesh.copy();result.apply_transform(trimesh.transformations.rotation_matrix(.713,[1,2,3],point=[0,0,0]));result.apply_translation([7,-4,3]);return result
def remesh(mesh):
 m=mesh.copy();v,f=trimesh.remesh.subdivide(m.vertices,m.faces);return trimesh.Trimesh(v,f,process=True)
def saddle():
 # Unstructured disk sampling, no radial rings or tensor grid.
 n=12;boundary=np.r_[np.c_[np.linspace(-16,16,n,endpoint=False),np.full(n,-12)],np.c_[np.full(n,16),np.linspace(-12,12,n,endpoint=False)],np.c_[np.linspace(16,-16,n,endpoint=False),np.full(n,12)],np.c_[np.full(n,-16),np.linspace(12,-12,n,endpoint=False)]]
 xy=np.r_[boundary,rng.uniform([-15.8,-11.8],[15.8,11.8],(160,2))];tri=Delaunay(xy).simplices;z=5+.8*np.sin(xy[:,0]*.16)*np.cos(xy[:,1]*.18)+.003*xy[:,0]*xy[:,1]
 v=np.r_[np.c_[xy,z],np.c_[xy,np.zeros(len(xy))]];nv=len(xy);f=[list(t) for t in tri]+[list(t[::-1]+nv) for t in tri]
 for i in range(len(boundary)):
  a=i;b=(i+1)%len(boundary);f.extend([[a,a+nv,b+nv],[a,b+nv,b]])
 m=trimesh.Trimesh(v,f,process=True);trimesh.repair.fix_normals(m);assert m.is_watertight;return m
cone=cadmesh(cq.Solid.makeCone(14,6,24));sphere=trimesh.creation.icosphere(subdivisions=2,radius=12);sphere.apply_translation([3,1,2]);housing=cq.Solid.makeBox(44,30,8).fuse(cq.Solid.makeCone(10,7,15,cq.Vector(22,15,8))).cut(cq.Solid.makeCylinder(3.2,28,cq.Vector(22,15,-1))).clean();housing=rotate(cadmesh(housing))
outer=cq.Shape.cast(BRepPrimAPI_MakeTorus(22,5,4*np.pi/3).Shape());inner=cq.Shape.cast(BRepPrimAPI_MakeTorus(22,3.2,4*np.pi/3).Shape());pipe=rotate(cadmesh(outer.cut(inner)));slab=saddle();ellipsoid=trimesh.creation.icosphere(subdivisions=2,radius=10);v=ellipsoid.vertices.copy();theta=np.arctan2(v[:,1],v[:,0]);v*=np.array([1.,.72,1.25]);v*= (1+.07*np.sin(3*theta))[:,None];ellipsoid.vertices=v
cases=[('cone',cone,'authored heldout truncated cone; no saved reference CAD'),('cone-rotated',rotate(cone),'rigid transform of frozen cone; rotation invariance'),('sphere-icosphere',sphere,'independent geodesic sphere triangulation via trimesh'),('sphere-remeshed',remesh(sphere),'face subdivision preserves original piecewise-planar source; remeshing invariance'),('tapered-housing-rotated',housing,'authored mixed stock, conical housing and through bore, rigidly rotated'),('bent-hollow-pipe',pipe,'authored 240-degree hollow torus segment, rigidly rotated'),('freeform-saddle',slab,'seeded Delaunay unstructured saddle slab'),('freeform-saddle-rotated',rotate(slab),'rigid transform of same unstructured slab; rotation invariance'),('warped-ellipsoid',ellipsoid,'non-analytic warped ellipsoid challenge')]
opened=slab.copy();opened.update_faces(np.arange(len(opened.faces))!=0);cases.append(('open-negative',opened,'one triangle removed from saddle; must not export closed CAD'))
records=[]
for cid,mesh,description in cases:
 folder=OUT/cid;folder.mkdir(exist_ok=True);p=folder/'source.stl';mesh.export(p);records.append({'id':cid,'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size,'triangles':len(mesh.faces),'description':description,'license':'CC0-1.0; generated demonstration geometry dedicated to public domain','creator':'Meshmelt contributors','expected_role':'negative control' if cid=='open-negative' else 'heldout challenge; outcome unknown','training_use':False})
nist=OUT/'nist/NIST Test Artifact online.STL';assert nist.exists();records.append({'id':'nist-external','path':str(nist),'sha256':hashlib.sha256(nist.read_bytes()).hexdigest(),'bytes':nist.stat().st_size,'triangles':len(trimesh.load(nist,force='mesh').faces),'description':'Official NIST Additive Manufacturing Test Artifact, external challenge; no STEP reference obtained','license':'US government public domain,17USC105; attribution NIST','provenance':str(OUT/'nist/PROVENANCE.json'),'training_use':False})
payload={'frozen_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'protocol':'Frozen before broad fitter integration/tuning. Every listed input and every failure retained. No CAD truth used during conversion. Rigid transformation and remeshing invariance cases are explicit.','per_case_supervisor_timeout_seconds':90,'fit_target_mm':.1,'samples_per_direction':2000,'cases':records}
manifest.write_text(json.dumps(payload,indent=2));(OUT/'GENERATED-GEOMETRY-LICENSE.txt').write_text('Generated heldout demonstration geometries are dedicated to the public domain under CC0-1.0. No warranty. NIST artifact has its separate official US-government public-domain provenance.\n');print('FROZEN',len(records),'cases');print([(r['id'],r['triangles']) for r in records])
