import unittest,tempfile,json
from pathlib import Path
import numpy as np
import trimesh
from mesh2cad.segment import Segmenter,load_mesh
from mesh2cad.fit import couple_revolution_supports
from recovery.convert import _convert_primary
from recovery.editability import exercise_step
from recovery.occ_tools import tessellate
from mesh2cad.brep import write_step
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox,BRepPrimAPI_MakeCylinder
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.gp import gp_Pnt,gp_Dir,gp_Ax2

class CoupledSupportTests(unittest.TestCase):
    def test_owned_flange_both_orientations_are_compact_and_editable(self):
        fixture=Path(__file__).parent/'fixtures'/'coupled_supports'
        with tempfile.TemporaryDirectory() as directory:
            for variant in ('fine','3axis'):
                source=fixture/variant;output=Path(directory)/variant;output.mkdir()
                quality=_convert_primary(source/'input.stl',output/'candidate.step',policy='analytic',samples=500)
                self.assertTrue(quality['acceptance']['accepted'])
                self.assertEqual(quality['step_quality']['surface_type_counts'],{'cylinder':6,'plane':6,'cone':1})
                construction=json.loads((output/'candidate.construction.json').read_text())
                self.assertEqual(construction['faces_fallback'],0)
                coupled=construction['coupled_supports']
                self.assertTrue(coupled['applied'])
                self.assertLessEqual(coupled['max_construction_vertex_displacement_mm'],coupled['fit_budget_mm'])
                self.assertTrue(construction['support_derived_circles'])
                edits=exercise_step(output/'candidate.step',output/'edits',source/'reference.step')
                for edit in edits['operations']:self.assertTrue(edit['passed'],edit)

    def hole(self,angle):
        axis=np.array([np.sin(angle),0.,np.cos(angle)])
        stock=BRepPrimAPI_MakeBox(gp_Pnt(-10.,-10.,-3.),20.,20.,6.).Shape()
        tool=BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*(-10*axis)),gp_Dir(*axis)),2.,20.).Shape()
        shape=BRepAlgoAPI_Cut(stock,tool).Shape();vertices,faces,_=tessellate(shape,.002,.1)
        return shape,trimesh.Trimesh(vertices,faces,process=True)

    def test_real_oblique_hole_and_original_arrays_are_not_snapped(self):
        _,mesh=self.hole(.2);seg=Segmenter(mesh);regions=seg.run()
        vertices=mesh.vertices.copy();normals={i:r.prim.n.copy() for i,r in enumerate(regions) if r.kind=='plane'}
        axes={i:r.prim.a.copy() for i,r in enumerate(regions) if r.kind=='cylinder'}
        result,construction,report=couple_revolution_supports(mesh,regions,seg.tol)
        self.assertTrue(axes)
        for i,axis in axes.items():np.testing.assert_allclose(result[i].prim.a,axis,atol=1e-12,rtol=0)
        for i,normal in normals.items():
            if abs(normal[2])>.9:np.testing.assert_array_equal(result[i].prim.n,normal)
            np.testing.assert_array_equal(regions[i].prim.n,normal)
        np.testing.assert_array_equal(mesh.vertices,vertices)

    def test_simple_through_hole_retains_standard_acceptance_and_four_edits(self):
        shape,mesh=self.hole(0.)
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);mesh.export(folder/'input.stl');write_step(shape,str(folder/'reference.step'))
            quality=_convert_primary(folder/'input.stl',folder/'candidate.step',policy='analytic',samples=500)
            self.assertTrue(quality['acceptance']['accepted'])
            self.assertEqual(quality['step_quality']['surface_type_counts'],{'plane':6,'cylinder':1})
            edits=exercise_step(folder/'candidate.step',folder/'edits',folder/'reference.step')
            for edit in edits['operations']:self.assertTrue(edit['passed'],edit)

if __name__=='__main__':unittest.main()
