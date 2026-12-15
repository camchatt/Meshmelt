"""Finished candidates remain accessible without falsifying quality acceptance."""
import asyncio, copy, json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from fastapi import FastAPI
from converter_app import mesh_routes
from converter_app.candidate_download import candidate_download
from converter_app.services.mesh_jobs import MeshJobs
from recovery.cad_export import PHYSICAL, classify

class CandidateDownloadTests(unittest.TestCase):
    def quality(self):
        required = [*PHYSICAL, 'sampled_fidelity_within_target', 'has_recovered_curved_faces', 'source_intersection_preflight_passed']
        return {'validation_policy': 'mesh', 'criteria_policy': 'general_smooth', 'reconstruction': {'strategy': 'general_smooth', 'status': 'rejected'},
                'required_acceptance_checks': required,
                'acceptance': {**dict.fromkeys(required, True), 'accepted': False, 'exact_curve_on_surface_valid': False}}

    def test_exact_failure_warns_and_does_not_change_acceptance(self):
        quality = self.quality(); original = copy.deepcopy(quality)
        result = candidate_download({'status': 'rejected', 'quality': quality})
        self.assertTrue(result['allowed']); self.assertTrue(result['warning_required'])
        self.assertEqual(result['failed_checks'], ['exact_curve_on_surface_valid'])
        self.assertEqual(result['check_results'], [{'check': 'exact_curve_on_surface_valid', 'label': 'CAD edge-to-surface consistency', 'status': 'failed'}])
        self.assertIn('exact_curve_on_surface_valid', result['reason'])
        self.assertEqual(quality, original); self.assertFalse(classify(quality)['allowed'])

    def test_combined_smooth_exact_is_diagnostic_but_strict_warns(self):
        quality=self.quality();quality['validation_policy']='analytic'
        quality['required_acceptance_checks'].remove('exact_curve_on_surface_valid')
        quality['acceptance']['accepted']=True
        smooth=candidate_download({'status':'complete','policy':'analytic','quality':quality})
        self.assertTrue(smooth['allowed']);self.assertFalse(smooth['warning_required'])
        strict=candidate_download({'status':'complete','policy':'mesh','quality':quality})
        self.assertEqual(strict['failed_checks'],['exact_curve_on_surface_valid'])

    def test_combined_legacy_rejection_keeps_exact_warning_without_rewriting_report(self):
        q=self.quality();q.pop('validation_policy');original=copy.deepcopy(q)
        result=candidate_download({'status':'rejected','policy':'analytic','quality':q})
        self.assertEqual(result['failed_checks'],['exact_curve_on_surface_valid'])
        self.assertTrue(result['allowed']);self.assertEqual(q,original)

    def test_combined_validated_early_download_and_cancellation(self):
        quality=self.quality();quality['acceptance'].update(accepted=True,exact_curve_on_surface_valid=True)
        job={'status':'running','export_complete':True,'policy':'mesh','quality':quality}
        self.assertTrue(candidate_download(job)['allowed'])
        job['export_complete']=False;self.assertFalse(candidate_download(job)['allowed'])
        job.update(status='cancelled',export_complete=True);self.assertFalse(candidate_download(job)['allowed'])

    def test_multiple_failed_and_missing_checks_are_named(self):
        quality = self.quality(); quality['acceptance']['sampled_fidelity_within_target'] = False
        quality['acceptance'].pop('source_immutable')
        result = candidate_download({'status': 'rejected', 'quality': quality})
        rows = {row['check']: row['status'] for row in result['check_results']}
        self.assertEqual(rows['source_immutable'], 'not_verified')
        self.assertEqual(rows['sampled_fidelity_within_target'], 'failed')
        self.assertTrue(result['above_tolerance']); self.assertTrue(result['allowed'])

    def test_accepted_download_has_no_warning_and_optional_diagnostic_is_ignored(self):
        quality = self.quality(); quality['acceptance'].update(accepted=True, exact_curve_on_surface_valid=True)
        quality['acceptance']['optional_diagnostic'] = False
        result = candidate_download({'status': 'complete', 'quality': quality})
        self.assertTrue(result['allowed']); self.assertFalse(result['warning_required'])
        self.assertEqual(result['failed_checks'], [])

    def test_missing_report_and_source_preflight_failure_are_explicit(self):
        result = candidate_download({'status': 'rejected'})
        self.assertTrue(result['allowed']); self.assertEqual(result['failed_checks'], ['quality_report'])
        result = candidate_download({'status': 'rejected', 'quality': self.quality(), 'source_intersections': {'passed': False}})
        self.assertIn('source_intersection_preflight_passed', result['failed_checks']); self.assertTrue(result['allowed'])

    def test_malformed_check_declaration_warns_instead_of_crashing(self):
        for declaration in ([], ['ok', {}], 'bad'):
            quality = self.quality(); quality['required_acceptance_checks'] = declaration
            result = candidate_download({'status': 'rejected', 'quality': quality})
            self.assertIn('required_acceptance_checks', result['failed_checks']); self.assertTrue(result['allowed'])

    def test_step_filename_preserves_original_stem_and_is_safe(self):
        from converter_app.candidate_download import step_download_filename
        for original, expected in [
            ('sonoff_ultra.3mf', 'sonoff_ultra_meshmelt.step'),
            ('My part.v2.STL', 'My part.v2_meshmelt.step'),
            ('nested/part.obj', 'part_meshmelt.step'),
            ('C:\\models\\part.3mf', 'part_meshmelt.step'),
            ('part?:bad.stl', 'part__bad_meshmelt.step'),
            ('花.stl', '花_meshmelt.step'),
            ('', 'model_meshmelt.step'),
        ]:
            with self.subTest(original=original):
                self.assertEqual(step_download_filename({'name': original}), expected)

    def get(self, app, path):
        messages = []
        async def receive(): return {'type': 'http.request', 'body': b'', 'more_body': False}
        async def send(message): messages.append(message)
        scope = {'type': 'http', 'asgi': {'version': '3.0', 'spec_version': '2.4'}, 'http_version': '1.1',
                 'method': 'GET', 'scheme': 'http', 'path': path, 'raw_path': path.encode(), 'root_path': '',
                 'query_string': b'', 'headers': [(b'host', b'test')], 'server': ('test', 80), 'client': ('test', 1234), 'state': {}}
        asyncio.run(app(scope, receive, send))
        start = next(m for m in messages if m['type'] == 'http.response.start')
        return start['status'], dict(start['headers']), b''.join(m.get('body', b'') for m in messages if m['type'] == 'http.response.body')

    def test_existing_rejected_job_get_and_http_download_return_original_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            jobs = MeshJobs(root=Path(directory)); job_id = 'a' * 32
            try:
                folder = Path(directory)/job_id; folder.mkdir()
                metadata = {'id': job_id, 'name': 'sonoff_ultra.3mf', 'status': 'rejected', 'error': 'The candidate did not meet every quality gate.'}
                (folder/'job.json').write_text(json.dumps(metadata), encoding='utf8')
                evaluation = self.quality(); evaluation['download'] = {'allowed': False}
                report_bytes = json.dumps(evaluation).encode(); (folder/'candidate.evaluation.json').write_bytes(report_bytes)
                step = b"ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n"
                (folder/'candidate.step').write_bytes(step)
                app = FastAPI(); app.include_router(mesh_routes.router, prefix='/api')
                with patch.object(mesh_routes, 'jobs', jobs):
                    status, _, content = self.get(app, f'/api/mesh/jobs/{job_id}')
                    self.assertEqual(status, 200); job = json.loads(content)
                    self.assertTrue(job['step_download_ready']); self.assertFalse(job['quality']['acceptance']['accepted'])
                    self.assertIn('exact_curve_on_surface_valid', job['error']); self.assertTrue(job['quality']['download']['allowed'])
                    status, headers, content = self.get(app, f'/api/mesh/jobs/{job_id}/download/step')
                    self.assertEqual(status, 200); self.assertEqual(content, step)
                    self.assertEqual(headers[b'content-disposition'], b'attachment; filename="sonoff_ultra_meshmelt.step"')
                    self.assertEqual(headers[b'x-meshmelt-step-validation'], b'warning')
                    self.assertEqual(json.loads(headers[b'x-meshmelt-failed-checks']), ['exact_curve_on_surface_valid'])
                    for state in ('running', 'preparing', 'failed', 'cancelled'):
                        metadata['status'] = state; (folder/'job.json').write_text(json.dumps(metadata), encoding='utf8')
                        self.assertFalse(jobs.get(job_id)['step_download_ready'])
                        status, _, _ = self.get(app, f'/api/mesh/jobs/{job_id}/download/step'); self.assertEqual(status, 409, state)
                    metadata['status'] = 'rejected'; (folder/'job.json').write_text(json.dumps(metadata), encoding='utf8')
                    (folder/'candidate.step').unlink(); self.assertFalse(jobs.get(job_id)['step_download_ready'])
                    status, _, _ = self.get(app, f'/api/mesh/jobs/{job_id}/download/step'); self.assertEqual(status, 404)
                self.assertEqual((folder/'candidate.evaluation.json').read_bytes(), report_bytes)
            finally: jobs.close()

if __name__ == '__main__': unittest.main()
