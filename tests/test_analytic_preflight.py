"""Source-interior preflight must stop false fits before native BRep repair."""
import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
import trimesh
from mesh2cad.fit import Cone,Cylinder
from mesh2cad.segment import Region
from recovery.convert import check_analytic_source_fit,UnsupportedAnalyticFit,convert_mesh


def false_cone():
    angle=np.arange(16)*2*np.pi/16
    vertices=np.c_[np.cos(angle),np.sin(angle),np.full(16,.1)]
    mesh=trimesh.Trimesh(vertices,[[0,i,i+1] for i in range(1,15)],process=False)
    region=Region('cone',Cone([0,0,0],[0,0,1],0,np.arctan(10)),{0})
    region.tris=np.arange(len(mesh.faces))
    return mesh,region


def cylinder(facets):
    mesh=trimesh.creation.cylinder(radius=10,height=3,sections=facets)
    region=Region('cylinder',Cylinder([0,0,0],[0,0,1],10),{0})
    region.tris=np.flatnonzero(np.abs(mesh.face_normals[:,2])<.5)
    return mesh,region


class AnalyticPreflightTests(unittest.TestCase):
    def test_cone_boundary_fit_does_not_certify_triangle_interiors(self):
        mesh,region=false_cone()
        self.assertLess(np.max(abs(region.prim.dist(mesh.vertices))),1e-12)
        with self.assertRaises(UnsupportedAnalyticFit) as caught:
            check_analytic_source_fit(mesh,[region],.01)
        report=caught.exception.report
        self.assertEqual(report['failed_region_count'],1)
        self.assertEqual(report['regions'][0]['kind'],'cone')
        self.assertGreater(report['regions'][0]['sample_max_mm'],.09)
        self.assertIn('before BRep',str(caught.exception))

    def test_ordinary_chord_sag_uses_requested_budget_not_segmentation_budget(self):
        mesh,region=cylinder(128)
        # About .003 mm sag is larger than the impeller's .0004 fitting tolerance.
        check_analytic_source_fit(mesh,[region],.01)
        mesh,region=cylinder(16)
        with self.assertRaises(UnsupportedAnalyticFit):check_analytic_source_fit(mesh,[region],.01)

    def test_numerical_margin_does_not_reject_boundary_equality(self):
        mesh,region=false_cone()
        from recovery.convert import region_samples
        maximum=float(np.max(abs(region.prim.dist(region_samples(mesh,region.tris)))))
        check_analytic_source_fit(mesh,[region],maximum-5e-11)
        with self.assertRaises(UnsupportedAnalyticFit):check_analytic_source_fit(mesh,[region],maximum-1e-6)

    def test_nonfinite_fit_report_is_strict_json_serializable(self):
        mesh,region=false_cone()
        region.prim=SimpleNamespace(dist=lambda points:np.full(len(points),np.nan))
        with self.assertRaises(UnsupportedAnalyticFit) as caught:
            check_analytic_source_fit(mesh,[region],.01)
        import json
        encoded=json.dumps(caught.exception.report,allow_nan=False)
        self.assertIsNone(json.loads(encoded)['regions'][0]['sample_max_mm'])
        self.assertIn('non-finite',str(caught.exception))

    def test_invalid_fit_stops_before_builder_without_fallback(self):
        mesh,region=false_cone()
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'mesh.stl';source.write_bytes(mesh.export(file_type='stl'))
            seg=SimpleNamespace(run=lambda:[region])
            with patch('mesh2cad.segment.load_mesh',return_value=mesh), \
                 patch('mesh2cad.segment.Segmenter',return_value=seg), \
                 patch('mesh2cad.segment.flag_unresolved'), \
                 patch('mesh2cad.brep.Builder') as builder:
                with self.assertRaises(UnsupportedAnalyticFit):
                    convert_mesh(source,Path(temp)/'out.step',policy='analytic',strategy='generic',allow_fallback=False)
                builder.assert_not_called()

    def test_catchable_failure_preserves_explicit_faceted_fallback_and_diagnostic(self):
        mesh,region=false_cone()
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'mesh.stl';source.write_bytes(mesh.export(file_type='stl'));before=source.read_bytes()
            output=Path(temp)/'out.step'
            faceted={'acceptance':dict.fromkeys(('accepted','valid_complete_solid','sampled_fidelity_within_target','manifold_step_topology','manifold_source_topology','source_topology_preserved','source_immutable','exact_curve_on_surface_valid'),True),'total_seconds':0.,'representation':{'classification':'faceted_solid'}}
            with patch('mesh2cad.segment.load_mesh',return_value=mesh), \
                 patch('mesh2cad.segment.Segmenter',return_value=SimpleNamespace(run=lambda:[region])), \
                 patch('mesh2cad.segment.flag_unresolved'), \
                 patch('mesh2cad.brep.Builder') as builder, \
                 patch('recovery.faceted.recover_faceted',return_value=faceted) as fallback:
                quality=convert_mesh(source,output,policy='analytic',strategy='generic')
            builder.assert_not_called();fallback.assert_called_once()
            self.assertEqual(quality['representation']['classification'],'faceted_solid')
            self.assertTrue(quality['automatic_fallback']['used'])
            import json
            diagnostic=json.loads(output.with_name('smooth-out.evaluation.json').read_text())
            self.assertEqual(diagnostic['analytic_fit_preflight']['failed_region_count'],1)
            self.assertFalse(diagnostic['acceptance']['accepted'])
            self.assertEqual(source.read_bytes(),before)

if __name__=='__main__':unittest.main()
