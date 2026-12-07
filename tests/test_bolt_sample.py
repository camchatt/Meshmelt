import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from converter_app import mesh_routes
from converter_app.services.mesh_jobs import MeshJobs


class BoltSampleTests(unittest.TestCase):
    def test_sample_supplies_only_owner_confirmed_dimensions(self):
        service = MagicMock()
        service.create.return_value = {'id': 'sample'}
        with patch.object(mesh_routes, 'jobs', service):
            self.assertEqual(mesh_routes.bolt_sample(), {'id': 'sample'})
        data, name = service.create.call_args.args
        self.assertEqual(name, 'Bolt_Test.stl')
        self.assertEqual(service.create.call_args.kwargs['intent'], {
            'thread_pitch_mm': 1.5, 'head_diameter_mm': 16.0, 'overall_length_mm': 34.8})
        self.assertGreater(len(data), 0)

    def test_replaced_sample_cannot_inherit_confirmed_dimensions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / 'fixtures/mesh_recovery/Bolt_Test.stl'
            fixture.parent.mkdir(parents=True)
            fixture.write_bytes(b'not the confirmed sample')
            service = MagicMock()
            with patch.object(mesh_routes, 'REPO_ROOT', root), patch.object(mesh_routes, 'jobs', service):
                with self.assertRaises(HTTPException) as error:
                    mesh_routes.bolt_sample()
            self.assertEqual(error.exception.status_code, 500)
            service.create.assert_not_called()

    def test_sample_dimensions_persist_and_other_uploads_have_no_preset(self):
        with tempfile.TemporaryDirectory() as directory:
            jobs = MeshJobs(root=Path(directory))
            jobs.pool.shutdown(wait=True)
            jobs.pool = MagicMock()
            sample = jobs.create(b'stl fixture', 'Bolt_Test.stl', intent=mesh_routes.BOLT_INTENT)
            saved = json.loads((jobs.folder(sample['id']) / 'job.json').read_text(encoding='utf8'))
            self.assertEqual(saved['intent'], mesh_routes.BOLT_INTENT)
            self.assertEqual(saved['policy'], 'analytic')
            jobs.active = None
            upload = jobs.create(b'another stl', 'other.stl')
            self.assertNotIn('intent', upload)
            jobs.close()


if __name__ == '__main__':
    unittest.main()
