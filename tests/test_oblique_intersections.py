import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from OCP.Geom import Geom_CylindricalSurface, Geom_Plane
from OCP.gp import gp_Ax3, gp_Pnt, gp_Dir, gp_Pln
from OCP.BRep import BRep_Tool
from mesh2cad.intersections import closed_cylinder_edge, _intersection_branches
from recovery.convert import _convert_primary
from recovery.editability import exercise_step


class ObliqueIntersectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.supports = [Geom_CylindricalSurface(gp_Ax3(gp_Pnt(0,0,0),gp_Dir(0,0,1)),9),
                        Geom_CylindricalSurface(gp_Ax3(gp_Pnt(0,0,12),gp_Dir(1,0,.2)),2)]
        cls.branch = next(b for b in _intersection_branches(*cls.supports) if b.Curve().IsClosed())
        curve = cls.branch.Curve()
        cls.points = np.array([curve.Value(t).Coord() for t in np.linspace(curve.FirstParameter(),curve.LastParameter(),65)])

    def build(self, points=None, **kwargs):
        options = dict(closed=True, fit_budget=1e-6, chord_budget=.05)
        options.update(kwargs)
        return closed_cylinder_edge(*self.supports, self.points if points is None else points, **options)

    def test_shared_3d_and_two_pcurves_retain_geometry_tolerance_and_source(self):
        original = self.points.copy()
        edge, report = self.build()
        self.assertIsNotNone(edge, report)
        self.assertTrue(report['accepted'])
        self.assertEqual(report['matching_branches'], 1)
        self.assertLess(report['physical_support_gap_mm'], 1e-7)
        self.assertLess(report['paired_pcurve_gap_mm'], 1e-7)
        self.assertLessEqual(BRep_Tool.Tolerance_s(edge), 1e-7)
        np.testing.assert_array_equal(self.points, original)
        reverse, evidence = self.build(self.points[::-1])
        self.assertIsNotNone(reverse, evidence)
        self.assertEqual(reverse.Orientation(), edge.Reversed().Orientation())

    def test_open_and_incomplete_closed_boundaries_are_declined(self):
        self.assertIsNone(self.build(closed=False)[0])
        partial = np.vstack([self.points[:33], self.points[0]])
        edge, report = self.build(partial)
        self.assertIsNone(edge)
        self.assertIn('cover', report['reason'])

    def test_duplicate_matching_branches_are_ambiguous(self):
        with patch('mesh2cad.intersections._intersection_branches', return_value=[self.branch, self.branch]):
            edge, report = self.build()
        self.assertIsNone(edge)
        self.assertEqual(report['matching_branches'], 2)

    def test_source_fit_and_reverse_chord_budgets_are_not_relaxed(self):
        displaced = self.points.copy(); displaced[10] += [0.,.01,0.]
        self.assertIsNone(self.build(displaced)[0])
        edge, report = self.build(chord_budget=1e-6)
        self.assertIsNone(edge)
        self.assertIn('bidirectional', report['reason'])

    def test_tangent_parallel_and_unsupported_pairs_are_declined(self):
        tangent = Geom_CylindricalSurface(gp_Ax3(gp_Pnt(0,11,0),gp_Dir(1,0,0)),2)
        plane = Geom_Plane(gp_Pln(gp_Pnt(0,0,0),gp_Dir(0,0,1)))
        for second in (tangent, self.supports[0], plane):
            edge, report = closed_cylinder_edge(self.supports[0],second,self.points,closed=True,fit_budget=1e-6,chord_budget=.05)
            self.assertIsNone(edge, report)
            self.assertFalse(report['accepted'])

    def test_owned_manifold_both_orientations_are_compact_exact_and_editable(self):
        fixture = Path(__file__).parent/'fixtures'/'oblique_intersections'
        with tempfile.TemporaryDirectory() as directory:
            for variant in ('fine','3axis'):
                source = fixture/variant; output = Path(directory)/variant; output.mkdir()
                quality = _convert_primary(source/'input.stl',output/'candidate.step',policy='analytic',samples=500)
                self.assertTrue(quality['acceptance']['accepted'])
                self.assertTrue(quality['acceptance']['source_immutable'])
                self.assertEqual(quality['step_quality']['surface_type_counts'], {'cylinder':6,'plane':7})
                report = json.loads((output/'candidate.construction.json').read_text())
                self.assertEqual(report['faces_fallback'],0)
                boundaries = report['shared_cylinder_intersections']
                self.assertEqual(len(boundaries),4)
                for boundary in boundaries:
                    self.assertTrue(boundary['accepted'],boundary)
                    self.assertLessEqual(boundary['source_vertex_to_curve_max_mm'],boundary['fit_budget_mm'])
                edits = exercise_step(output/'candidate.step',output/'edits',reference_path=source/'reference.step')
                for edit in edits['operations']:
                    self.assertTrue(edit['passed'],edit)


if __name__ == '__main__':
    unittest.main()
