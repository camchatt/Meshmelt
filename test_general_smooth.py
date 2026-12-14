"""General fitting on frozen new inputs; smooth coverage and exact gates."""
from pathlib import Path
import unittest,tempfile,json,hashlib,shutil
import numpy as np,trimesh
from recovery.convert import convert_mesh
from recovery.occ_tools import read_step,faces_of
from recovery.editability import _precise_bounds
from recovery.projected_graph import build
from recovery.validation import reverse_parameters
from converter_app.mesh_routes import step_export_allowed
FIXTURES=Path(__file__).resolve().parent/'fixtures/broad-unseen-2026-12-09'

class GeneralSmoothTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory();cls.out=Path(cls.tmp.name);cls.results={}
  for cid in ['cone','cone-rotated','sphere-icosphere','sphere-remeshed','freeform-saddle','freeform-saddle-rotated']:
   folder=cls.out/cid;folder.mkdir();source=folder/'arbitrary-input.stl';shutil.copyfile(FIXTURES/cid/'source.stl',source);p=folder/'candidate.step';q=convert_mesh(source,p,policy='analytic',strategy='general_smooth',samples=500);cls.results[cid]=(p,q)
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def test_general_analytic_and_natural_closed_supports(self):
  for cid in ['cone','cone-rotated']:
   p,q=self.results[cid];self.assertEqual(q['step_quality']['surface_type_counts'],{'cone':1,'plane':2});self.assertTrue(q['acceptance']['accepted']);self.assertTrue(q['representation']['fully_smooth_source_coverage'])
  for cid in ['sphere-icosphere','sphere-remeshed']:
   p,q=self.results[cid];self.assertEqual(q['step_quality']['surface_type_counts'],{'sphere':1});self.assertEqual(q['step_quality']['solids'],1);self.assertTrue(q['acceptance']['exact_curve_on_surface_valid']);self.assertFalse(q['acceptance']['accepted']);self.assertTrue(q['download']['above_tolerance']);self.assertTrue(step_export_allowed({'status':'rejected','quality':q}))
 def test_unstructured_graph_is_real_six_face_smooth_solid(self):
  for cid in ['freeform-saddle','freeform-saddle-rotated']:
   p,q=self.results[cid];self.assertTrue(q['acceptance']['accepted'],q['acceptance']);self.assertEqual(q['step_quality']['surface_type_counts'],{'bspline':5,'plane':1});self.assertTrue(q['representation']['fully_smooth_source_coverage']);self.assertEqual(len(faces_of(read_step(p))),6)
   report=q['reconstruction']['projected_graph']['construction'];self.assertTrue(report['no_overhang_guard']);self.assertLess(report['boundary_motion_max_mm'],.01);self.assertFalse(report['source_mesh_modified']);self.assertLess(q['fidelity']['step_surface_to_mesh']['max_mm'],.1)
 def test_rotation_and_subdivision_stability(self):
  from OCP.gp import gp_Trsf
  from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
  a,_=self.results['freeform-saddle'];b,_=self.results['freeform-saddle-rotated'];matrix=trimesh.transformations.rotation_matrix(.713,[1,2,3]);matrix[:3,3]=[7,-4,3];inverse=np.linalg.inv(matrix);t=gp_Trsf();t.SetValues(*map(float,inverse[:3].reshape(-1)));restored=BRepBuilderAPI_Transform(read_step(b),t,True).Shape();np.testing.assert_allclose(_precise_bounds(read_step(a)),_precise_bounds(restored),atol=.002)
  a,qa=self.results['sphere-icosphere'];b,qb=self.results['sphere-remeshed'];np.testing.assert_allclose(_precise_bounds(read_step(a)),_precise_bounds(read_step(b)),atol=.00001);self.assertLess(abs(qa['step_quality']['volume']/qb['step_quality']['volume']-1),1e-6)
 def test_above_target_and_exact_failure_candidate_http_download(self):
  from test_smooth_primitives import SmoothPrimitiveTests
  path,q=self.results['sphere-icosphere'];status,payload=SmoothPrimitiveTests.get_export(self,q,path);self.assertEqual(status,200);self.assertEqual(hashlib.sha256(payload).hexdigest(),hashlib.sha256(path.read_bytes()).hexdigest());bad=json.loads(json.dumps(q));bad['acceptance']['exact_curve_on_surface_valid']=False;status,payload=SmoothPrimitiveTests.get_export(self,bad,path);self.assertEqual(status,200);self.assertEqual(payload,path.read_bytes())
 def test_graph_rejects_open_and_non_graph_sources(self):
  with self.assertRaises(ValueError):build(trimesh.creation.icosphere(subdivisions=1),.1)
  mesh=trimesh.load(FIXTURES/'freeform-saddle/source.stl',process=True);mesh.update_faces(np.arange(len(mesh.faces))!=0)
  with self.assertRaises(ValueError):build(mesh,.1)
 def test_per_face_budget_expands_without_skipping_faces(self):
  uv=np.zeros((75,2));tri=np.arange(75).reshape(-1,3);labels=np.arange(25);vertex_faces=np.repeat(labels,3);_,_,r=reverse_parameters(uv,tri,labels,vertex_faces,np.zeros((4,2)),np.zeros(4,dtype=int),budget=6);self.assertEqual(r['requested_budget'],6);self.assertGreaterEqual(r['face_coverage_expanded_budget'],54);self.assertEqual(r['faces_covered_by_vertices'],25);self.assertEqual(r['faces_covered_by_centroids'],25)
 def test_frozen_inputs_immutable(self):
  manifest=json.loads((FIXTURES/'FROZEN-MANIFEST.json').read_text())
  for r in manifest['cases']:
   p=Path(r['path']);p=p if p.is_absolute() else FIXTURES/p;self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),r['sha256'])
if __name__=='__main__':unittest.main()
