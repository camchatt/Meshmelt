import unittest
import numpy as np
from OCP.gp import gp_Pnt
from OCP.TColgp import TColgp_Array1OfPnt
from OCP.Geom import Geom_BezierCurve
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.BRepFill import BRepFill
from OCP.BRepAdaptor import BRepAdaptor_Surface
from recovery.support_join import JoinRuledSupportPlan, join_ruled_supports


def edge(radius, height):
    poles = TColgp_Array1OfPnt(1, 4)
    for i, (x, y, z) in enumerate([(1, 0, 0), (1, .5, .3), (.5, 1, .7), (0, 1, 1)], 1):
        poles.SetValue(i, gp_Pnt(radius*x, radius*y, z+height))
    return BRepBuilderAPI_MakeEdge(Geom_BezierCurve(poles)).Edge()


class SupportJoinTests(unittest.TestCase):
    def test_temporary_proxy_partitions_retain_original_face_ids_and_uv(self):
        from recovery.surface_proxy import surface_proxy, exact_surface_points
        from recovery.occ_tools import faces_of
        edges = [edge(r, z) for z, r in [(0, 2), (.2, 2.05), (.4, 2.4), (.6, 3)]]
        faces = [BRepFill.Face_s(a, b) for a, b in zip(edges, edges[1:])]
        joined, _ = join_ruled_supports(faces, JoinRuledSupportPlan())
        diagnostics = {}
        vertices, triangles, labels, uv, parents, adaptors, _ = surface_proxy(joined, .01, partition_c0=True, diagnostics=diagnostics)
        self.assertEqual(len(faces_of(joined)), 1)
        self.assertEqual(diagnostics['authoritative_cad_faces'], 1)
        self.assertEqual(diagnostics['proxy_faces'], 3)
        self.assertEqual(set(labels), {0})
        self.assertEqual(set(parents), {0})
        np.testing.assert_allclose(vertices, exact_surface_points(uv, parents, adaptors), atol=1e-12, rtol=0)
        self.assertGreater(len(triangles), 0)

    def test_final_trimmed_native_solid_retains_volume_and_curve_agreement(self):
        from recovery.thread_kernel import ThreadPlan, construct_thread
        from recovery.support_join import join_native_flank_faces
        from recovery.occ_tools import faces_of, solid_checks
        from recovery.curve_consistency import curve_consistency
        profile = ((-.6, 3), (-.35, 3.2), (-.1, 4), (.1, 4), (.35, 3.3), (.6, 3))
        plan = ThreadPlan(root_radius_mm=3, crest_radius_mm=4, pitch_mm=1.5,
                          length_mm=3, root_width_mm=1.2, crest_width_mm=.2,
                          profile_points_mm=profile)
        before, _ = construct_thread(plan)
        for smooth in (False,True):
            with self.subTest(smooth=smooth):
                result, report = join_native_flank_faces(before, plan,smooth_flanks=smooth)
                self.assertEqual(len(faces_of(before)) - len(faces_of(result)), 2)
                self.assertAlmostEqual(solid_checks(before)['volume'], solid_checks(result)['volume'], places=7)
                self.assertTrue(curve_consistency(result)['within_numerical_bound'])
                self.assertEqual([group['input_faces'] for group in report['groups']], [2, 2])
                if smooth:
                    for group in report['groups']:
                        self.assertTrue(group['smoothing']['genuine_C1_profile'])
                        self.assertLessEqual(group['smoothing']['common_basis_control_hull_bound_mm'],5e-7)

    def test_exact_join_preserves_nonlinear_profile_and_internal_creases(self):
        # Deliberately nonlinear root-to-crest profile. A single straight flank
        # would be wrong; the composed support must retain every measured row.
        profile = [(0, 2), (.2, 2.05), (.4, 2.4), (.6, 3)]
        edges = [edge(r, z) for z, r in profile]
        faces = [BRepFill.Face_s(a, b) for a, b in zip(edges, edges[1:])]
        result, report = join_ruled_supports(faces, JoinRuledSupportPlan())
        surface = BRepAdaptor_Surface(result).BSpline()
        self.assertEqual(report['input_faces'], 3)
        self.assertEqual(report['output_faces'], 1)
        self.assertFalse(report['profile_modified'])
        self.assertEqual(surface.VDegree(), 1)
        self.assertEqual(list(surface.VMultiplicities()), [2, 1, 1, 2])
        self.assertLessEqual(report['native_identity_max_mm'], 1e-12)
        for index, face in enumerate(faces):
            before = BRepAdaptor_Surface(face).BSpline()
            for u in np.linspace(0, 1, 13):
                for v in np.linspace(0, 1, 7):
                    self.assertLess(before.Value(float(u), float(v)).Distance(surface.Value(float(u), float(index+v))), 1e-12)

    def test_disconnected_or_incompatible_supports_are_rejected(self):
        faces = [BRepFill.Face_s(edge(2, 0), edge(2.5, .3)),
                 BRepFill.Face_s(edge(2.6, .3), edge(3, .6))]
        with self.assertRaisesRegex(ValueError, 'identical boundary'):
            join_ruled_supports(faces, JoinRuledSupportPlan())
        with self.assertRaises(ValueError):
            join_ruled_supports(faces[:1], JoinRuledSupportPlan())
        with self.assertRaises(TypeError):
            join_ruled_supports(faces, {})


if __name__ == '__main__':
    unittest.main()
