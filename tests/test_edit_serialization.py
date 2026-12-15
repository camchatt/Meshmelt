import unittest
import tempfile
from pathlib import Path
from recovery.editability import checked_edit_export, _rational_geometry_evidence
from recovery.occ_tools import read_step
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.gp import gp_Trsf,gp_Vec

class EditSerializationTests(unittest.TestCase):
    def test_rational_drill_export_preserves_geometry_and_raw_exact_validity(self):
        source = read_step(Path(__file__).parent/'fixtures'/'planar_quantization'/'drill-serialization.step')
        with tempfile.TemporaryDirectory() as folder:
            shape, report = checked_edit_export(source,Path(folder)/'drill.step')
            self.assertTrue(report['final_raw_exact_valid'])
            self.assertIn('rational_export',report)
            self.assertTrue(BRepCheck_Analyzer(shape,True,False,True).IsValid())
            evidence = report['rational_export']['final_raw_geometry']
            self.assertLess(evidence['volume_change_mm3'],1e-7)
            for direction in evidence['bidirectional_trimmed_surface_to_brep']:
                self.assertLess(direction['max_distance_mm'],1e-7)

    def test_planar_support_export_retains_tolerances_and_passes_fresh_raw(self):
        source=read_step(Path(__file__).parent/'fixtures'/'planar_quantization'/'drill-planar-support.step')
        with tempfile.TemporaryDirectory() as folder:
            shape,report=checked_edit_export(source,Path(folder)/'drill.step')
            self.assertTrue(report['final_raw_exact_valid'])
            conversion=report['native_planar_export']['conversion']
            self.assertTrue(conversion['same_3d_curve_handles'])
            self.assertTrue(conversion['unchanged_edge_and_face_tolerances'])
            self.assertTrue(report['native_planar_export']['final_raw_curve_consistency']['within_numerical_bound'])
            self.assertTrue(BRepCheck_Analyzer(read_step(Path(folder)/'drill.step'),True,False,True).IsValid())

    def test_geometry_guard_rejects_a_real_translation(self):
        source=BRepPrimAPI_MakeBox(10.,10.,10.).Shape()
        transform=gp_Trsf();transform.SetTranslation(gp_Vec(.001,0,0))
        shifted=BRepBuilderAPI_Transform(source,transform,True).Shape()
        with self.assertRaisesRegex(RuntimeError,'changed measured 3D geometry'):
            _rational_geometry_evidence(source,shifted)

if __name__=='__main__':unittest.main()
