"""Regressions for source-derived section topology and stable curve correspondence."""
import unittest
import numpy as np
import trimesh
from recovery.layered_sections import build,periodic_section,_circle
from recovery.occ_tools import tessellate,solid_checks

class LayeredSectionTests(unittest.TestCase):
    def test_periodic_seam_is_invariant_to_vertex_start_and_order(self):
        p=np.array([[0,-6,0],[0,-6,1],[0,6,1],[0,6,.02],[0,0,0],[0,-6,0]],float)
        expected=periodic_section(p,64)
        q=np.roll(p[:-1],2,axis=0);q=np.vstack([q,q[0]])
        np.testing.assert_allclose(periodic_section(q,64),expected,atol=1e-12)
        np.testing.assert_allclose(periodic_section(p[::-1],64),expected,atol=1e-12)
        self.assertAlmostEqual(expected[0,1],0)
    def test_round_fit_uses_source_points_and_rejects_nonround(self):
        theta=np.linspace(0,2*np.pi,80,endpoint=False);p=np.c_[7+2*np.cos(theta),-3+2*np.sin(theta)]
        c,r,report=_circle(p,.05);np.testing.assert_allclose(c,[7,-3],atol=1e-10);self.assertAlmostEqual(r,2)
        self.assertLess(report['max_radial_residual_mm'],1e-10)
        with self.assertRaises(ValueError):_circle(p*np.array([3,1]),.05)
    def test_non_layered_closed_source_is_declined(self):
        with self.assertRaisesRegex(ValueError,'pair of separated'):build(trimesh.creation.box([80,12,1]),.1)
    def test_two_layers_post_and_bore_reconstruct_as_one_solid(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox,BRepPrimAPI_MakeCylinder
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse,BRepAlgoAPI_Cut
        from OCP.gp import gp_Pnt,gp_Dir,gp_Ax2
        def cylinder(x,y,z,r,h):return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x,y,z),gp_Dir(0,0,1)),r,h).Shape()
        base=BRepPrimAPI_MakeBox(gp_Pnt(0,0,0),80,12,1).Shape()
        grip=BRepPrimAPI_MakeBox(gp_Pnt(10,2,3),60,8,2).Shape()
        shape=BRepAlgoAPI_Fuse(BRepAlgoAPI_Fuse(base,cylinder(40,6,.5,1.2,3)).Shape(),grip).Shape()
        shape=BRepAlgoAPI_Cut(shape,cylinder(4,6,-1,1.2,3)).Shape()
        v,f,_=tessellate(shape,.05,.15);mesh=trimesh.Trimesh(v,f,process=True)
        original=mesh.vertices.copy();result,report=build(mesh,.1)
        checks=solid_checks(result);self.assertTrue(checks['closed_solid']);self.assertEqual(checks['solids'],1)
        self.assertEqual(checks['free_edges'],0);self.assertIsNotNone(report['bore'])
        np.testing.assert_allclose(report['post']['center_local_mm'],[40,6],atol=.05)
        np.testing.assert_allclose(report['bore']['center_local_mm'],[4,6],atol=.05)
        np.testing.assert_array_equal(mesh.vertices,original)
        self.assertEqual(report['faces_fallback'],0)
        self.assertLessEqual(report['intersection_refinement']['max_curve_movement_mm'],1e-4)
        import tempfile
        from pathlib import Path
        from mesh2cad.brep import write_step
        from recovery.occ_tools import read_step
        from OCP.BRepCheck import BRepCheck_Analyzer
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'roundtrip.step';write_step(result,path,tolerance=1e-7)
            self.assertTrue(BRepCheck_Analyzer(read_step(path),True,True,True).IsValid())

if __name__=='__main__':unittest.main()
