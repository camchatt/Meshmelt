"""Optional CAD isocurves follow actual surfaces and stay inside face trims."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon,BRepBuilderAPI_MakeFace,BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.gp import gp_Pnt,gp_Pln,gp_Dir,gp_Circ,gp_Ax2
from OCP.TopoDS import TopoDS
from recovery.occ_tools import faces_of,face_info,surface_isocurves


def rectangle(x0,y0,x1,y1):
    polygon=BRepBuilderAPI_MakePolygon()
    for x,y in [(x0,y0),(x1,y0),(x1,y1),(x0,y1)]:polygon.Add(gp_Pnt(x,y,0))
    polygon.Close();return polygon.Wire()


def face_with_hole(hole):
    maker=BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0,0,0),gp_Dir(0,0,1)),rectangle(-5,-5,5,5))
    maker.Add(TopoDS.Wire_s(hole.Reversed()))
    return maker.Face()


class SurfaceIsocurveTests(unittest.TestCase):
    def test_trimmed_plane_circle_hole_has_no_crossing_segments(self):
        circle=gp_Circ(gp_Ax2(gp_Pnt(0,0,0),gp_Dir(0,0,1)),2.)
        hole=BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(circle).Edge()).Wire()
        segments,report=surface_isocurves(face_with_hole(hole))
        self.assertEqual(report['status'],'complete',report)
        self.assertGreater(report['curve_count'],6)
        self.assertEqual(report['faces_drawn'],1)
        for a,b in segments.reshape(-1,2,3):
            self.assertTrue(abs(a[0]-b[0])<1e-8 or abs(a[1]-b[1])<1e-8)
            for fraction in np.linspace(0,1,51):
                point=a+(b-a)*fraction
                self.assertAlmostEqual(point[2],0.,places=8)
                self.assertLessEqual(max(abs(point[:2])),5+1e-8)
                self.assertGreaterEqual(np.linalg.norm(point[:2]),2-1e-7)

    def test_narrow_offcentre_hole_is_clipped_even_when_segment_midpoint_misses_it(self):
        segments,report=surface_isocurves(face_with_hole(rectangle(.2,-1,.3,1)))
        self.assertTrue(len(segments),report)
        horizontal=[(a,b) for a,b in segments.reshape(-1,2,3) if abs(a[1])<1e-8 and abs(b[1])<1e-8]
        self.assertEqual(len(horizontal),2)
        for a,b in horizontal:
            low,high=sorted((a[0],b[0]))
            self.assertTrue(high<=.2+1e-8 or low>=.3-1e-8,(a,b))

    def test_cylinder_isocurves_use_exact_axial_lines_and_interior_circles(self):
        cylinder=next(face for face in faces_of(BRepPrimAPI_MakeCylinder(5.,10.).Shape()) if face_info(face)['type']=='cylinder')
        segments,report=surface_isocurves(cylinder)
        self.assertEqual(report['status'],'complete',report)
        self.assertEqual(report['curve_count'],6)
        self.assertGreater(len(segments),20)
        axial=hoop=0
        for a,b in segments.reshape(-1,2,3):
            self.assertAlmostEqual(np.linalg.norm(a[:2]),5.,places=7)
            self.assertAlmostEqual(np.linalg.norm(b[:2]),5.,places=7)
            self.assertTrue(-1e-8<=a[2]<=10+1e-8 and -1e-8<=b[2]<=10+1e-8)
            if abs(a[2]-b[2])<1e-8:
                hoop+=1;self.assertGreater(a[2],0);self.assertLess(a[2],10)
                self.assertGreaterEqual(np.linalg.norm((a[:2]+b[:2])/2),5-.025-1e-8)
            else:
                axial+=1;np.testing.assert_allclose(a[:2],b[:2],atol=1e-8)
        self.assertGreater(hoop,0);self.assertEqual(axial,3)

    def test_display_budgets_report_skips_instead_of_failing(self):
        shape=BRepPrimAPI_MakeCylinder(5.,10.).Shape()
        for options in ({'max_faces':0},{'max_segments':0},{'time_budget_seconds':0},{'max_edges_per_face':0}):
            with self.subTest(options=options):
                segments,report=surface_isocurves(shape,**options)
                self.assertEqual(len(segments),0)
                self.assertEqual(report['status'],'unavailable')
                self.assertEqual(report['faces_skipped'],3)
                self.assertTrue(report['limitations'])

    def test_nonzero_display_caps_are_enforced(self):
        shape=BRepPrimAPI_MakeCylinder(5.,10.).Shape()
        segments,report=surface_isocurves(shape,max_faces=1,max_segments=5)
        self.assertLessEqual(len(segments),5)
        self.assertLessEqual(report['faces_drawn'],1)
        self.assertGreaterEqual(report['faces_skipped'],2)
        self.assertTrue(report['limitations'])

    def test_candidate_payload_uses_cad_isocurves_and_optional_failure_stays_previewable(self):
        from recovery.browser_worker import candidate_preview
        shape=BRepPrimAPI_MakeCylinder(5.,10.).Shape()
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);candidate_preview(folder,shape)
            display=json.loads((folder/'candidate.display.json').read_text())
            self.assertEqual(display['iso_source'],'brep_surface_isocurves')
            self.assertGreater(len(display['iso_positions']),0)
            self.assertEqual(len(display['iso_positions'])//6,display['iso_report']['segment_count'])
            self.assertEqual(display['authoritative_representation'],'brep')
            with patch('recovery.occ_tools.surface_isocurves',side_effect=RuntimeError('Unsupported optional display')):
                candidate_preview(folder,shape)
            display=json.loads((folder/'candidate.display.json').read_text())
            self.assertEqual(display['iso_positions'],[])
            self.assertEqual(display['iso_report']['status'],'unavailable')
            self.assertTrue(display['positions']);self.assertTrue(display['edge_positions'])


if __name__=='__main__':unittest.main()
