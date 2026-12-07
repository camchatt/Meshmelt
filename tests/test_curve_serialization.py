import tempfile
import unittest
from pathlib import Path
import cadquery as cq
from OCP.BRepCheck import BRepCheck_Analyzer
from recovery.occ_tools import faces_of,read_step
from recovery.curve_consistency import prepare_step_representation,read_normalized_step
from mesh2cad.brep import write_step


class CurveSerializationTests(unittest.TestCase):
    def test_portable_cylinder_retains_volume_and_step_bytes(self):
        shape=cq.Workplane('XY').circle(3).extrude(5).val().wrapped
        with tempfile.TemporaryDirectory() as directory:
            prepared,_=prepare_step_representation(shape,directory)
            path=Path(directory)/'final.step';self.assertTrue(write_step(prepared,str(path)));before=path.read_bytes()
            final,report=read_normalized_step(path)
            self.assertTrue(BRepCheck_Analyzer(final,True,False,True).IsValid())
            from OCP.BRepGProp import BRepGProp
            from OCP.GProp import GProp_GProps
            props=GProp_GProps();BRepGProp.VolumeProperties_s(final,props,1e-10)
            self.assertAlmostEqual(props.Mass(),45*3.141592653589793,places=5)
            self.assertEqual(len(faces_of(final)),3);self.assertEqual(path.read_bytes(),before)
            self.assertTrue(report['same_surface_handles']);self.assertTrue(report['same_3d_curve_handles'])
            self.assertTrue(report['source_step_immutable'])

    def test_parametric_helical_roundtrip_records_raw_and_normalized_checks(self):
        from recovery.thread_kernel import ThreadPlan,construct_thread
        from recovery.support_join import join_native_flank_faces
        profile=((-0.6,3),(-.35,3.2),(-.1,4),(.1,4),(.35,3.3),(.6,3))
        plan=ThreadPlan(root_radius_mm=3,crest_radius_mm=4,pitch_mm=1.5,length_mm=3,
            root_width_mm=1.2,crest_width_mm=.2,profile_points_mm=profile)
        native,_=construct_thread(plan);native,_=join_native_flank_faces(native,plan,smooth_flanks=True)
        with tempfile.TemporaryDirectory() as directory:
            prepared,_=prepare_step_representation(native,directory)
            path=Path(directory)/'thread.step';self.assertTrue(write_step(prepared,str(path)));before=path.read_bytes()
            raw=BRepCheck_Analyzer(read_step(path),True,False,True).IsValid()
            final,report=read_normalized_step(path)
            self.assertEqual(report['raw_import_exact_curve_on_surface_valid'],raw)
            self.assertTrue(report['normalized_exact_curve_on_surface_valid'])
            self.assertTrue(BRepCheck_Analyzer(final,True,False,True).IsValid())
            self.assertLessEqual(report['normalized_max_curve_pcurve_distance_mm'],1e-6)
            self.assertLessEqual(report['max_annotated_edge_tolerance_mm'],1e-6)
            self.assertTrue(report['same_surface_handles']);self.assertTrue(report['same_3d_curve_handles'])
            self.assertEqual(path.read_bytes(),before)

    def test_import_normalization_rejects_invalid_geometry_and_loose_bound(self):
        from unittest.mock import patch
        from OCP.BRep import BRep_Builder,BRep_Tool
        from OCP.gp import gp_Vec
        from recovery.occ_tools import edges_of
        shape=cq.Workplane('XY').box(2,3,4).val().wrapped;edge=edges_of(shape)[0]
        curve=BRep_Tool.Curve_s(edge,0.,0.).Translated(gp_Vec(.1,.2,.3))
        BRep_Builder().UpdateEdge(edge,curve,1e-7)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'immutable.step';path.write_bytes(b'immutable source marker')
            with patch('recovery.occ_tools.read_step',return_value=shape):
                with self.assertRaisesRegex(RuntimeError,'not ordinarily valid'):read_normalized_step(path)
            with self.assertRaises(ValueError):read_normalized_step(path,bound_mm=.01)
            self.assertEqual(path.read_bytes(),b'immutable source marker')


if __name__=='__main__':unittest.main()
