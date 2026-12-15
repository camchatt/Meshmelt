"""Quantized skinny planar facets must not introduce uneditable CAD seams."""
import tempfile
import unittest
from pathlib import Path
import numpy as np
from mesh2cad.segment import Segmenter, load_mesh
from mesh2cad.brep import Builder
from recovery.occ_tools import read_step, solid_checks
from recovery.editability import reference_fillet, match_straight_edge, exercise_step
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
from OCP.BRepCheck import BRepCheck_Analyzer

FIXTURE = Path(__file__).parent / 'fixtures' / 'planar_quantization'

class PlanarQuantizationTests(unittest.TestCase):
    def plane_pair(self, rise=0., reverse_fit=False):
        from mesh2cad.segment import Region
        from mesh2cad.fit import fit_plane
        seg = object.__new__(Segmenter)
        seg.tol = 1e-5
        seg.a_flat = np.deg2rad(.5)
        seg.np = 2
        seg.padj = {0: {1: None}, 1: {0: None}}
        points = [np.array([[0.,0,0],[1,0,0],[1,1,0],[0,1,0]]),
                  np.array([[1.,0,0],[2,0,rise],[2,1,rise],[1,1,0]])]
        seg._region_points = lambda patches: np.concatenate([points[i] for i in sorted(patches)])
        seg._orientation = lambda plane, patches: float(np.sign(plane.n[2]))
        regions = []
        for i in range(2):
            plane = fit_plane(points[i])
            if i == 1 and reverse_fit:
                plane.n *= -1
            regions.append(Region('plane', plane, [i], float(np.sign(plane.n[2]))))
        return seg, regions

    def test_arbitrary_plane_normal_sign_does_not_split_coplanar_faces(self):
        seg, regions = self.plane_pair(reverse_fit=True)
        self.assertEqual(len(seg._merge_same(regions)), 1)

    def test_small_real_crease_exceeding_distance_budget_is_preserved(self):
        seg, regions = self.plane_pair(rise=.001, reverse_fit=True)
        self.assertEqual(len(seg._merge_same(regions)), 2)

    def test_quantized_skinny_triangle_supports_native_and_serialized_edits(self):
        mesh = load_mesh(str(FIXTURE / 'input.stl'))
        original = mesh.vertices.copy()
        seg = Segmenter(mesh)
        regions = seg.run()
        self.assertEqual(len(regions), 9)
        for region in regions:
            self.assertLess(np.abs(region.prim.dist(mesh.vertices[np.unique(mesh.faces[region.tris])])).max(), seg.tol)
        reference = read_step(FIXTURE / 'reference.step')
        expected, points = reference_fillet(reference, .3)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'candidate.step'
            builder = Builder(mesh, regions, seg.tol)
            builder.build_and_write(target)
            candidate = read_step(target)
            operation = BRepFilletAPI_MakeFillet(candidate)
            operation.Add(.3, match_straight_edge(candidate, points))
            operation.Build()
            self.assertTrue(operation.IsDone())
            self.assertTrue(BRepCheck_Analyzer(operation.Shape(), True, False, True).IsValid())
            self.assertAlmostEqual(solid_checks(operation.Shape())['volume'], solid_checks(expected)['volume'], delta=1e-4)
            result = exercise_step(target, Path(folder) / 'edits', FIXTURE / 'reference.step')
            for edit in result['operations']:
                self.assertTrue(edit['passed'], edit)
        np.testing.assert_array_equal(mesh.vertices, original)

if __name__ == '__main__':
    unittest.main()
