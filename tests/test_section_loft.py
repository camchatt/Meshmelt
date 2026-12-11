import math
import unittest

from pydantic import ValidationError
from OCP.gp import gp_Ax2, gp_Pnt, gp_Dir, gp_Circ
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from recovery.section_loft import SectionLoftPlan, construct_section_loft
from recovery.occ_tools import bbox_diag, solid_checks


class SectionLoftTests(unittest.TestCase):
    def test_direct_source_section_does_not_blend_across_sharp_shoulder(self):
        import tempfile
        import numpy as np
        import trimesh
        from pathlib import Path
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
        from OCP.BRepMesh import BRepMesh_IncrementalMesh
        from OCP.StlAPI import StlAPI_Writer
        from recovery.section_profiles import radial_profile_at_z
        shaft = BRepPrimAPI_MakeCylinder(2, 5).Shape()
        head = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, 5), gp_Dir(0, 0, 1)), 4, 2).Shape()
        shape = BRepAlgoAPI_Fuse(shaft, head).Shape()
        BRepMesh_IncrementalMesh(shape, .001, False, .05, False)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'shoulder.stl'
            self.assertTrue(StlAPI_Writer().Write(shape, str(path)))
            mesh = trimesh.load(path, force='mesh', process=True)
            angles = np.linspace(0, 2 * math.pi, 37, endpoint=False)
            below = radial_profile_at_z(mesh, 5 - .002, angles)
            above = radial_profile_at_z(mesh, 5 + .002, angles)
            np.testing.assert_allclose(below, 2, atol=.002)
            np.testing.assert_allclose(above, 4, atol=.002)

    def test_continuous_support_replaces_section_seams_on_known_frustum(self):
        # The same known linear radius field can be represented by many ruled
        # faces or one continuous lateral support. Geometric truth is known.
        wires = []
        for z in range(9):
            circle = gp_Circ(gp_Ax2(gp_Pnt(0, 0, z), gp_Dir(0, 0, 1)), 2 + z / 8)
            wires.append(BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(circle).Edge()).Wire())
        ruled, before = construct_section_loft(wires, SectionLoftPlan(representation='ruled'))
        smooth, after = construct_section_loft(wires, SectionLoftPlan())
        oracle = math.pi * 8 * (2 ** 2 + 2 * 3 + 3 ** 2) / 3
        for shape in (ruled, smooth):
            self.assertTrue(solid_checks(shape)['closed_solid'])
            props = GProp_GProps()
            BRepGProp.VolumeProperties_s(shape, props, 1e-8)
            self.assertAlmostEqual(props.Mass(), oracle, delta=oracle * 1e-7)
            _, bounds = bbox_diag(shape)
            self.assertAlmostEqual(bounds[0, 2], 0, delta=1e-5)
            self.assertAlmostEqual(bounds[1, 2], 8, delta=1e-5)
        self.assertEqual(before['native_face_count'], 10)
        self.assertEqual(after['native_face_count'], 3)
        self.assertFalse(after['exact_same_domain_merge'])
        self.assertTrue(after['requires_independent_deviation_validation'])
        self.assertEqual(after['input_boundary_edge_counts'], [1, 1])

    def test_invalid_or_unbounded_loft_requests_rejected(self):
        for values in ({'precision_mm': 0}, {'precision_mm': float('nan')},
                       {'precision_mm': .1}, {'representation': 'mesh'}):
            with self.assertRaises(ValidationError):
                SectionLoftPlan(**values)
        with self.assertRaises(ValueError):
            construct_section_loft([], SectionLoftPlan())

    def test_physical_seams_correspond_despite_different_periodic_parameters(self):
        from OCP.Geom import Geom_Circle
        from recovery.section_loft import correspond_periodic_sections
        first = gp_Circ(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 2)
        boundary = BRepBuilderAPI_MakeWire()
        for i in range(4):
            boundary.Add(BRepBuilderAPI_MakeEdge(first, .2 + i * math.pi / 2,
                                              .2 + (i + 1) * math.pi / 2).Edge())
        curves = []
        for z in (2, 4, 6, 8):
            angle = z * .2
            frame = gp_Ax2(gp_Pnt(0, 0, z), gp_Dir(0, 0, 1),
                           gp_Dir(math.cos(angle), math.sin(angle), 0))
            curves.append(Geom_Circle(gp_Circ(frame, 2)))
        wires, report = correspond_periodic_sections(boundary.Wire(), curves)
        result, operation = construct_section_loft(wires, SectionLoftPlan(align_compatible_edges=False))
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(result, props, 1e-8)
        self.assertAlmostEqual(props.Mass(), math.pi * 4 * 8, delta=1e-5)
        self.assertEqual(operation['native_face_count'], 6)
        self.assertEqual(report['traversal_direction'], 1)
        self.assertFalse(report['section_curves_refitted'])
        from OCP.TopoDS import TopoDS
        reverse_wires, reverse_report = correspond_periodic_sections(TopoDS.Wire_s(boundary.Wire().Reversed()), curves)
        reversed_result, _ = construct_section_loft(reverse_wires, SectionLoftPlan(align_compatible_edges=False))
        BRepGProp.VolumeProperties_s(reversed_result, props, 1e-8)
        self.assertAlmostEqual(abs(props.Mass()), math.pi * 4 * 8, delta=1e-5)
        self.assertEqual(reverse_report['traversal_direction'], -1)
        clockwise = Geom_Circle(gp_Circ(gp_Ax2(gp_Pnt(0, 0, 2), gp_Dir(0, 0, -1)), 2))
        with self.assertRaisesRegex(ValueError, 'monotone single angular circuit'):
            correspond_periodic_sections(boundary.Wire(), [clockwise])


    def test_auto_keeps_valid_axial_fit_warning_but_blocks_bad_trims(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import patch

        import numpy as np
        from recovery.cad_export import PHYSICAL
        from recovery.reconstruction import StrategyOptions
        from recovery.section_candidates import try_section_fit

        mesh = SimpleNamespace(euler_number=2, vertices=np.array([[0., 0., 0.], [1., 1., 5.]]))
        options = StrategyOptions(max_deviation_mm=.1)
        for exact_trims in (True, False):
            with self.subTest(exact_trims=exact_trims), TemporaryDirectory() as directory:
                output = Path(directory) / "candidate.step"
                checks = dict.fromkeys(PHYSICAL, True)
                checks.update(exact_curve_on_surface_valid=exact_trims, sampled_fidelity_within_target=False)
                report = {
                    "acceptance": {**checks, "accepted": False},
                    "required_acceptance_checks": list(checks),
                    "fidelity": {"mesh_to_step_max_with_proxy_bound_mm": .59, "step_to_mesh_max_with_proxy_bound_mm": .32},
                    "step_quality": {"surface_type_counts": {"bspline": 2, "plane": 2}},
                }

                def audited_candidate(reference, candidate, *args):
                    candidate.write_bytes(b"test STEP")
                    return report, object()

                with (
                    patch("recovery.section_candidates._sectionable", return_value=True),
                    patch("recovery.section_fitting.principal_axes", return_value=np.eye(3)),
                    patch("recovery.section_fitting.radial_vessel", side_effect=ValueError("unsupported")),
                    patch("recovery.section_fitting.axial_loft", return_value=(object(), {"strategy": "axial_section_loft"})),
                    patch("recovery.section_candidates.validate_candidate", side_effect=audited_candidate),
                ):
                    result = try_section_fit(mesh, output.with_name("source.stl"), output, options,
                                             lambda *_: None, {}, 100)

                if exact_trims:
                    self.assertEqual(result["reconstruction"]["status"], "above_tolerance")
                    self.assertTrue(result["download"]["above_tolerance"])
                    self.assertTrue(output.is_file())
                else:
                    self.assertIsNone(result)
                    self.assertFalse(output.exists())

if __name__ == '__main__':
    unittest.main()
