import unittest,tempfile,json
from pathlib import Path
import numpy as np
from mesh2cad.fit import Torus,Cylinder,_couple_torus_cylinder_boundaries
from mesh2cad.segment import Region
from recovery.convert import _convert_primary
from recovery.editability import exercise_step

class TorusCouplingTests(unittest.TestCase):
    def test_pulley_both_orientations_remain_compact_and_pass_four_edits(self):
        fixture=Path(__file__).parent/'fixtures'/'torus_coupling'
        with tempfile.TemporaryDirectory() as directory:
            for variant in ('fine','3axis'):
                source=fixture/variant;out=Path(directory)/variant;out.mkdir()
                quality=_convert_primary(source/'input.stl',out/'candidate.step',policy='analytic',samples=500)
                self.assertTrue(quality['acceptance']['accepted'])
                self.assertEqual(quality['step_quality']['surface_type_counts'],{'torus':1,'cylinder':3,'plane':5})
                construction=json.loads((out/'candidate.construction.json').read_text())
                self.assertEqual(construction['faces_fallback'],0)
                coupling=construction['coupled_supports']
                self.assertTrue(any(r['accepted'] for r in coupling['torus_cylinder_constraints']))
                self.assertLessEqual(coupling['max_construction_vertex_displacement_mm'],coupling['fit_budget_mm'])
                self.assertTrue(coupling['support_intersection_circles'])
                edits=exercise_step(out/'candidate.step',out/'edits',source/'reference.step')
                for edit in edits['operations']:self.assertTrue(edit['passed'],edit)

    def pair(self,offset=0.,radius=5.):
        angle=np.linspace(0,2*np.pi,48,endpoint=False)
        xy=np.c_[offset+radius*np.cos(angle),radius*np.sin(angle)]
        z=np.sqrt(np.maximum(0.,4.-(np.linalg.norm(xy,axis=1)-5.)**2))
        points=np.c_[xy,z]
        torus=Torus([0,0,0],[0,0,1],0.,5.,2.)
        cylinder=Cylinder([offset,0,0],[0,0,1],radius)
        regions=[Region('torus',torus,[0]),Region('cylinder',cylinder,[1])]
        return points,regions

    def test_true_off_axis_intersection_is_declined_without_moving_supports(self):
        points,regions=self.pair(offset=.5)
        self.assertLess(np.max(np.abs(regions[0].prim.dist(points))),1e-12)
        self.assertLess(np.max(np.abs(regions[1].prim.dist(points))),1e-12)
        original=points.copy();indices=[np.arange(len(points))]*2
        output,vertices,report,circles=_couple_torus_cylinder_boundaries(points,regions,indices,points,1e-5,[1.,1.])
        self.assertFalse(report[0]['accepted']);self.assertFalse(circles)
        np.testing.assert_array_equal(vertices,original);np.testing.assert_array_equal(points,original)
        np.testing.assert_array_equal(output[1].prim.o,regions[1].prim.o)
        np.testing.assert_array_equal(output[0].prim.center,regions[0].prim.center)

    def test_tangent_profile_is_declined_without_inventing_two_boundary_circles(self):
        points,regions=self.pair(radius=7.)
        _,vertices,report,circles=_couple_torus_cylinder_boundaries(points,regions,[np.arange(len(points))]*2,points,1e-5,[1.,1.])
        self.assertFalse(report[0]['accepted']);self.assertIn('Tangent',report[0]['declined_reason'])
        self.assertFalse(circles);np.testing.assert_array_equal(vertices,points)

if __name__=='__main__':unittest.main()
