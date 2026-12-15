"""Smooth analytic family and actual warned-export regressions."""
import unittest,tempfile,json,hashlib,threading,socket,time,urllib.request,urllib.error
from pathlib import Path
from unittest.mock import patch,MagicMock
import trimesh
from fastapi import FastAPI
from converter_app import mesh_routes
from recovery.convert import convert_mesh
from recovery.smooth_primitives import screen
from recovery.occ_tools import read_step,faces_of,face_info
from recovery.cad_export import classify
ROOT=Path(__file__).resolve().parent


class SmoothPrimitiveTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory();cls.folder=Path(cls.tmp.name);cls.results={}
  import cadquery as cq
  from OCP.BRepPrimAPI import BRepPrimAPI_MakeTorus
  cls.sources=cls.folder/'sources';cls.sources.mkdir()
  base=cq.Solid.makeBox(40,30,6);cylinder=lambda r,h,z=0:cq.Solid.makeCylinder(r,h,cq.Vector(20,15,z))
  shapes={'01-drilled-plate':base.cut(cylinder(5,8,-1)),'02-stepped-shaft':cylinder(8,10).fuse(cylinder(5,10,10)).clean(),'03-torus-ring':cq.Shape.cast(BRepPrimAPI_MakeTorus(20,4).Shape()),'04-boss-mount':base.fuse(cylinder(6,8,6)).clean()}
  for name,shape in shapes.items():
   target=cls.sources/name;target.mkdir();shape.exportStl(str(target/'source.stl'),tolerance=.04,angularTolerance=.15)
  for name,expected in [('01-drilled-plate',7),('02-stepped-shaft',5),('03-torus-ring',1),('04-boss-mount',8)]:
   print('TEST BASELINE',name,flush=True);p=cls.folder/(name+'.step');q=convert_mesh(cls.sources/name/'source.stl',p,policy='analytic',strategy='auto',samples=500);cls.results[name]=(p,q,expected)
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def test_original_four_are_compact_analytic_not_faceted(self):
  for name,(p,q,count) in self.results.items():
   self.assertTrue(q['acceptance']['accepted'],(name,q['acceptance']));self.assertEqual(q['strategy'],'smooth_primitives');self.assertEqual(len(faces_of(read_step(p))),count);self.assertTrue(all(face_info(f)['type'] in ['cylinder','torus','plane'] for f in faces_of(read_step(p))));self.assertFalse(q.get('automatic_fallback'));self.assertTrue(mesh_routes.step_export_allowed({'status':'complete','quality':q}))
 def test_safe_unsupported_geometry(self):
  self.assertFalse(screen(trimesh.creation.icosphere())['supported']);self.assertFalse(screen(trimesh.creation.box())['supported'])
  mesh=trimesh.load(self.sources/'02-stepped-shaft/source.stl',process=True);mesh.vertices[0,0]+=.3;self.assertFalse(screen(mesh)['supported'])
 def get_export(self,q,path):
  import uvicorn
  app=FastAPI();app.include_router(mesh_routes.router,prefix='/api');service=MagicMock();service.get.return_value={'status':'rejected','quality':q};service.folder.return_value=path.parent
  listener=socket.socket();listener.bind(('127.0.0.1',0));port=listener.getsockname()[1];server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='error'));thread=threading.Thread(target=lambda:server.run(sockets=[listener]),daemon=True)
  with patch.object(mesh_routes,'jobs',service):
   thread.start()
   try:
    end=time.monotonic()+5
    while not server.started:
     if time.monotonic()>end:raise TimeoutError('Test HTTP server did not start')
     time.sleep(.01)
    try:
     with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/mesh/jobs/candidate/download/step',timeout=10) as r:return r.status,r.read()
    except urllib.error.HTTPError as error:return error.code,error.read()
   finally:server.should_exit=True;thread.join(5);listener.close()
 def test_actual_above_tolerance_and_invalid_candidate_http_download(self):
  p=self.folder/'candidate.step';q=convert_mesh(ROOT/'fixtures/mesh_recovery/irregular-dome.stl',p,policy='analytic',strategy='smooth_dome',strategy_options={'max_deviation_mm':.1},samples=500)
  self.assertFalse(q['acceptance']['accepted']);self.assertFalse(q['acceptance']['sampled_fidelity_within_target']);self.assertTrue(q['download']['allowed']);self.assertTrue(q['download']['above_tolerance']);self.assertFalse(q.get('automatic_fallback'))
  status,payload=self.get_export(q,p);self.assertEqual(status,200);self.assertEqual(hashlib.sha256(payload).hexdigest(),hashlib.sha256(p.read_bytes()).hexdigest())
  for key in ['valid_complete_solid','exact_curve_on_surface_valid','manifold_step_topology','source_topology_preserved','source_immutable']:
   bad=json.loads(json.dumps(q));bad['acceptance'][key]=False;status,payload=self.get_export(bad,p);self.assertEqual(status,200,key);self.assertEqual(payload,p.read_bytes(),key);self.assertEqual(classify(bad)['allowed'],key=='exact_curve_on_surface_valid',key)
   if key=='exact_curve_on_surface_valid':
    strict=json.loads(json.dumps(bad));strict['validation_policy']='mesh';self.assertFalse(classify(strict)['allowed'])
 def test_declared_edit_keeps_diagnostic_source_topology(self):
  p=self.folder/'bored.step';q=convert_mesh(self.sources/'02-stepped-shaft/source.stl',p,policy='analytic',strategy='smooth_primitives',strategy_options={'bore_diameter_mm':4.0},samples=500)
  self.assertFalse(q['acceptance']['source_topology_preserved']);self.assertTrue(q['acceptance']['design_topology_preserved']);self.assertTrue(q['download']['allowed']);self.assertTrue(q['download']['above_tolerance'])
  q['acceptance']['design_topology_preserved']=False;self.assertFalse(classify(q)['allowed'])
if __name__=='__main__':unittest.main()
