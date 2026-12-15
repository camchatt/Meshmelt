"""Actual faceted kernel recovery and failure/authority regression tests."""
import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np,trimesh
from recovery.convert import convert_mesh
from recovery.faceted import recover_faceted,REQUIRED_CHECKS
from recovery.mesh_learning import mesh_advice,load_model,CHECKPOINT
from converter_app.mesh_routes import step_export_allowed


class FacetedRecoveryTests(unittest.TestCase):
    def test_explicit_faceted_planar_solid_is_honest_and_exportable(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'box.stl';output=Path(folder)/'candidate.step'
            source.write_bytes(trimesh.creation.box().export(file_type='stl'));original=source.read_bytes()
            q=convert_mesh(source,output,policy='faceted',samples=100)
            self.assertTrue(q['acceptance']['accepted'])
            self.assertEqual(q['criteria_policy'],'faceted_source_fidelity')
            self.assertEqual(q['representation']['classification'],'faithful_faceted_solid')
            self.assertFalse(q['acceptance']['has_recovered_curved_faces'])
            self.assertTrue(all(q['acceptance'][k] for k in REQUIRED_CHECKS))
            self.assertTrue(step_export_allowed({'status':'complete','quality':q}))
            self.assertEqual(source.read_bytes(),original)

    def test_closed_multiple_bodies_preserved_and_open_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);first=trimesh.creation.box();second=first.copy();second.apply_translation([3,0,0])
            source=root/'two.stl';source.write_bytes(trimesh.util.concatenate([first,second]).export(file_type='stl'))
            q=recover_faceted(source,root/'two.step',samples=50)
            self.assertTrue(q['acceptance']['accepted']);self.assertEqual(q['step_quality']['solids'],2)
            opened=trimesh.Trimesh(first.vertices,first.faces[1:],process=False);opened.export(source)
            with self.assertRaisesRegex(ValueError,'closed'):recover_faceted(source,root/'open.step',samples=50)

    def test_nested_void_and_triangle_budget_reject(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);outer=trimesh.creation.box([3,3,3]);inner=trimesh.creation.box();inner.invert()
            source=root/'cavity.stl';trimesh.util.concatenate([outer,inner]).export(source)
            with self.assertRaisesRegex(ValueError,'nested cavity'):recover_faceted(source,root/'out.step',samples=50)
            outer.export(source)
            with patch('recovery.faceted.MAX_FACETED_TRIANGLES',5):
                with self.assertRaisesRegex(ValueError,'5-triangle fitting budget'):recover_faceted(source,root/'out.step',samples=50)

    def test_exact_serialized_failure_does_not_export_or_replace_smooth(self):
        from recovery.topology_audit import step_audit
        def fail(*args,**kwargs):
            q=step_audit(*args,**kwargs);q['exact_curve_on_surface_valid']=False;return q
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'box.stl';trimesh.creation.box().export(source)
            with patch('recovery.topology_audit.step_audit',side_effect=fail):
                q=convert_mesh(source,root/'candidate.step',policy='analytic',samples=50)
            # In Smooth the exact-only failure is a diagnostic; do not replace
            # an otherwise accepted smooth result merely to silence that check.
            self.assertTrue(q['acceptance']['accepted']);self.assertFalse(q['acceptance']['exact_curve_on_surface_valid'])
            self.assertFalse(q.get('automatic_fallback',{}).get('used',False))
            self.assertNotEqual(q.get('criteria_policy'),'faceted_source_fidelity')
            self.assertTrue(step_export_allowed({'status':'complete','policy':'analytic','quality':q}))

    def test_builder_failure_can_fallback_but_invalid_options_cannot(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'box.stl';trimesh.creation.box().export(source)
            with patch('recovery.convert._convert_primary',side_effect=RuntimeError('boundary failed')):
                q=convert_mesh(source,root/'candidate.step',policy='analytic',samples=50)
            self.assertTrue(q['acceptance']['accepted']);self.assertTrue(q['automatic_fallback']['used'])
            with self.assertRaises(ValueError):convert_mesh(source,root/'bad.step',policy='faceted',strategy='unknown',samples=50)

    def test_primary_failure_and_failed_fallback_leave_no_mismatched_candidate(self):
        from recovery.topology_audit import step_audit
        def fail(*args,**kwargs):
            q=step_audit(*args,**kwargs);q['exact_curve_on_surface_valid']=False;return q
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'box.stl';trimesh.creation.box().export(source)
            with patch('recovery.convert._convert_primary',side_effect=RuntimeError('boundary failed')), patch('recovery.topology_audit.step_audit',side_effect=fail):
                q=convert_mesh(source,root/'candidate.step',policy='analytic',samples=50)
            self.assertFalse(q['acceptance']['accepted']);self.assertFalse((root/'candidate.step').exists())
            self.assertTrue((root/'faceted-rejected-candidate.step').is_file())

    def test_mesh_checkpoint_validated_and_advisory_failure_cannot_reject_geometry(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);invalid=root/'bad.json';q=json.loads(CHECKPOINT.read_text());q['parameters']['std'][0][0]=0
            invalid.write_text(json.dumps(q))
            with self.assertRaisesRegex(ValueError,'scale'):load_model(invalid)
            source=root/'box.stl';trimesh.creation.box().export(source)
            with patch('recovery.mesh_learning.mesh_advice',side_effect=ValueError('corrupt checkpoint')):
                quality=convert_mesh(source,root/'candidate.step',policy='faceted',samples=50)
            self.assertTrue(quality['acceptance']['accepted']);self.assertEqual(quality['mesh_learning']['status'],'unavailable')
            self.assertEqual(mesh_advice(type('Large',(),{'faces':np.empty((100001,3))})())['status'],'resource_abstention')

if __name__=='__main__':unittest.main()
