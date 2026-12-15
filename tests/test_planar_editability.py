"""Strict coplanar consolidation enables actual edge edits without smoothing."""
import unittest,tempfile,json
from pathlib import Path
import trimesh
from recovery.faceted import recover_faceted
from recovery.editability import exercise_step
from mesh2cad.brep import write_step
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

class PlanarEditabilityTests(unittest.TestCase):
    def test_box_source_faces_consolidate_and_support_four_real_edits(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'box.stl';trimesh.creation.box([20,16,8]).apply_translation([10,8,4]).export(source)
            reference=root/'reference.step';write_step(BRepPrimAPI_MakeBox(20.,16.,8.).Shape(),str(reference))
            q=recover_faceted(source,root/'candidate.step',samples=500)
            self.assertTrue(q['acceptance']['accepted']);self.assertEqual(q['step_quality']['surface_type_counts'],{'plane':6})
            consolidation=q['representation']['planar_consolidation'];self.assertTrue(consolidation['used'])
            self.assertEqual(consolidation['input_faces'],12);self.assertEqual(consolidation['output_faces'],6)
            self.assertTrue(consolidation['source_geometry_preserved']);self.assertLess(consolidation['bbox_change_mm'],1e-7)
            report=exercise_step(root/'candidate.step',root/'edits',reference)
            self.assertEqual(len(report['operations']),4)
            for operation in report['operations']:self.assertTrue(operation['passed'],operation)

    def test_curved_facets_are_not_smoothed_into_analytic_surfaces(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'icosahedron.stl';trimesh.creation.icosphere(subdivisions=0,radius=8).export(source)
            q=recover_faceted(source,root/'candidate.step',samples=100)
            self.assertTrue(q['acceptance']['accepted']);self.assertEqual(q['step_quality']['surface_type_counts'],{'plane':20})
            self.assertFalse(q['representation']['smooth_surfaces_recovered'])

if __name__=='__main__':unittest.main()
