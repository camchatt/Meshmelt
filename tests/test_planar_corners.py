import unittest,tempfile,json
from pathlib import Path
import numpy as np
import trimesh
from mesh2cad.fit import Plane,couple_revolution_supports
from mesh2cad.segment import Region,Segmenter
from recovery.convert import _convert_primary
from recovery.editability import exercise_step

class PlanarCornerTests(unittest.TestCase):
    def test_rotated_polyhedron_supports_same_four_native_edits(self):
        root=Path(__file__).parent/'fixtures'/'planar_corners'
        with tempfile.TemporaryDirectory() as directory:
            out=Path(directory)
            quality=_convert_primary(root/'input.stl',out/'candidate.step',policy='analytic',samples=500)
            self.assertTrue(quality['acceptance']['accepted'])
            report=json.loads((out/'candidate.construction.json').read_text())['coupled_supports']
            self.assertTrue(report['wholly_planar_corner_construction'])
            self.assertLess(report['max_constraint_residual_mm'],1e-9)
            self.assertLess(report['max_construction_vertex_displacement_mm'],report['fit_budget_mm'])
            edits=exercise_step(out/'candidate.step',out/'edits',root/'reference.step')
            for edit in edits['operations']:self.assertTrue(edit['passed'],edit)

    def test_oblique_prism_supports_and_source_remain_unchanged(self):
        mesh=trimesh.creation.box([10,8,6]);mesh.vertices[:,0]+=.35*mesh.vertices[:,2]
        mesh.apply_transform(trimesh.transformations.rotation_matrix(.31,[1,2,3]))
        seg=Segmenter(mesh);regions=seg.run();vertices=mesh.vertices.copy()
        before=[(r.prim.o.copy(),r.prim.n.copy()) for r in regions]
        result,construction,report=couple_revolution_supports(mesh,regions,seg.tol)
        self.assertTrue(report['applied'])
        for region,(origin,normal) in zip(result,before):
            np.testing.assert_array_equal(region.prim.o,origin)
            np.testing.assert_array_equal(region.prim.n,normal)
        np.testing.assert_array_equal(mesh.vertices,vertices)
        self.assertLess(report['max_constraint_residual_mm'],1e-9)

    def test_inconsistent_overdetermined_corner_declines_without_changes(self):
        vertices=np.array([[0.,0,0],[0,1,0],[0,0,1],[1,0,0],[1,-1,1e-5],[1,0,-1+1e-5]])
        faces=np.array([[0,1,2],[0,2,3],[0,3,1],[0,4,5]])
        mesh=trimesh.Trimesh(vertices,faces,process=False)
        planes=[Plane([0,0,0],[1,0,0]),Plane([0,0,0],[0,1,0]),Plane([0,0,0],[0,0,1]),Plane([0,0,1e-5],[1,1,1])]
        regions=[]
        for i,plane in enumerate(planes):
            region=Region('plane',plane,[i]);region.tris=np.array([i]);regions.append(region)
        _,construction,report=couple_revolution_supports(mesh,regions,1e-3)
        self.assertFalse(report['applied'])
        self.assertIn('declined_reason',report)
        np.testing.assert_array_equal(construction,vertices)
        np.testing.assert_array_equal(mesh.vertices,vertices)

if __name__=='__main__':unittest.main()
