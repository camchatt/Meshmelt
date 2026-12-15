import unittest
import numpy as np,trimesh
from scripts.mesh_intersection_probe import nonadjacent_crossings

class MeshIntersectionProbeTests(unittest.TestCase):
 def test_nonadjacent_crossing_and_immutable_source(self):
  mesh=trimesh.Trimesh(vertices=[[-1,-1,0],[1,-1,0],[0,1,0],[0,-.5,-1],[0,-.5,1],[0,.5,0]],faces=[[0,1,2],[3,4,5]],process=False)
  before=mesh.vertices.copy();r=nonadjacent_crossings(mesh)
  self.assertEqual(len(r['hits']),1);self.assertGreater(r['hits'][0]['segment_length_mm'],0);np.testing.assert_array_equal(mesh.vertices,before);self.assertFalse(r['no_intersection_certified'])
 def test_nonfinite_crossing_endpoints_remain_blocking_diagnostic_hits(self):
  from unittest.mock import patch
  mesh=trimesh.Trimesh(vertices=[[-1,-1,0],[1,-1,0],[0,1,0],[0,-.5,-1],[0,-.5,1],[0,.5,0]],faces=[[0,1,2],[3,4,5]],process=False)
  with patch('igl.tri_tri_intersection_test_3d',return_value=(True,False,np.full((1,3),np.nan),np.full((1,3),np.nan))):r=nonadjacent_crossings(mesh)
  self.assertEqual(r['hits'][0]['classification'],'noncoplanar_intersection_without_finite_endpoints')
  self.assertNotIn('start',r['hits'][0]);self.assertFalse(r['no_intersection_certified'])
 def test_separated_and_shared_vertex_controls(self):
  for vertices,faces in [([[0,0,0],[1,0,0],[0,1,0],[0,0,2],[1,0,2],[0,1,2]],[[0,1,2],[3,4,5]]),([[0,0,0],[1,0,0],[0,1,0],[0,0,1]],[[0,1,2],[0,3,1]])]:
   r=nonadjacent_crossings(trimesh.Trimesh(vertices=vertices,faces=faces,process=False));self.assertEqual(r['hits'],[]);self.assertTrue(r['exhausted_nonadjacent_pairs']);self.assertFalse(r['no_intersection_certified'])

class SourceCrossingGuardTests(unittest.TestCase):
 def test_cache_is_bound_to_source_bytes(self):
  import tempfile,json
  from pathlib import Path
  from recovery.mesh_intersections import check_source_file
  with tempfile.TemporaryDirectory() as tmp:
   source=Path(tmp)/'mesh.stl';report=Path(tmp)/'check.json'
   crossed=trimesh.Trimesh(vertices=[[-1,-1,0],[1,-1,0],[0,1,0],[0,-.5,-1],[0,-.5,1],[0,.5,0]],faces=[[0,1,2],[3,4,5]],process=False)
   crossed.export(source);first=check_source_file(source,report);self.assertFalse(first['passed']);self.assertTrue(first['source_immutable'])
   trimesh.creation.box().export(source);second=check_source_file(source,report);self.assertTrue(second['passed']);self.assertNotEqual(first['source_sha256'],second['source_sha256']);self.assertEqual(second,check_source_file(source,report))
 def test_detected_crossings_block_step_export(self):
  from converter_app.mesh_routes import step_export_allowed
  self.assertFalse(step_export_allowed({'status':'complete','source_intersections':{'passed':False},'quality':{'acceptance':{'accepted':True}}}))
