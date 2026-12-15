"""Faceted exports require their own truthful representation and every safety check."""
import copy, unittest
from pydantic import ValidationError
from converter_app.mesh_routes import ConversionRequest, step_export_allowed

class FacetedExportTests(unittest.TestCase):
    def job(self):
        names=['valid_complete_solid','sampled_fidelity_within_target',
               'source_topology_preserved','manifold_step_topology',
               'manifold_source_topology','source_immutable','exact_curve_on_surface_valid']
        return {'status':'complete','quality':{
            'criteria_policy':'faceted_source_fidelity',
            'representation':{'classification':'faithful_faceted_solid'},
            'acceptance':{**dict.fromkeys(names,True),'accepted':True,'has_recovered_curved_faces':False},
            'required_acceptance_checks':names}}

    def test_faceted_request_and_incompatible_intent(self):
        self.assertEqual(ConversionRequest(policy='faceted').policy,'faceted')
        with self.assertRaises(ValidationError):
            ConversionRequest(policy='faceted',intent={'thread_pitch_mm':1.,'head_diameter_mm':5.,'overall_length_mm':10.})

    def test_export_requires_all_fixed_checks_even_if_not_declared(self):
        job=self.job();self.assertTrue(step_export_allowed(job))
        for key in job['quality']['required_acceptance_checks']:
            if key in ('exact_curve_on_surface_valid','sampled_fidelity_within_target'):continue
            invalid=copy.deepcopy(job)
            invalid['quality']['acceptance'][key]=False
            invalid['quality']['required_acceptance_checks'].remove(key)
            self.assertFalse(step_export_allowed(invalid),key)

    def test_faceted_exact_diagnostic_does_not_block_export(self):
        job=self.job();job['quality']['acceptance']['exact_curve_on_surface_valid']=False
        self.assertTrue(step_export_allowed(job))

    def test_planar_export_requires_supported_reconstruction_and_exact_geometry(self):
        job=self.job();q=job['quality'];q['criteria_policy']='planar_source_fidelity'
        q['representation']['classification']='planar_mesh_reconstruction'
        self.assertFalse(step_export_allowed(job))
        q['acceptance']['planar_reconstruction_supported']=True
        self.assertTrue(step_export_allowed(job))
        for key in ('planar_reconstruction_supported','exact_curve_on_surface_valid'):
            q['acceptance'][key]=False
            self.assertFalse(step_export_allowed(job))
            q['acceptance'][key]=True
        q['representation']['classification']='mixed_analytic'
        self.assertFalse(step_export_allowed(job))

    def test_generic_export_requires_exact_serialized_geometry(self):
        job=self.job();q=job['quality'];q['criteria_policy']='source_fidelity'
        q['acceptance']['has_recovered_curved_faces']=True
        q['acceptance'].pop('exact_curve_on_surface_valid')
        self.assertFalse(step_export_allowed(job))
        q['acceptance']['exact_curve_on_surface_valid']=False
        self.assertFalse(step_export_allowed(job))
        q['acceptance']['exact_curve_on_surface_valid']=True
        self.assertTrue(step_export_allowed(job))

    def test_additional_declared_checks_are_enforced(self):
        job=self.job();job['quality']['required_acceptance_checks'].append('additional_check')
        self.assertFalse(step_export_allowed(job))
        job['quality']['acceptance']['additional_check']=True
        self.assertTrue(step_export_allowed(job))

    def test_rejects_wrong_representation_missing_declaration_or_incomplete_job(self):
        for value in ('smooth','',None):
            job=self.job();job['quality']['representation']['classification']=value
            self.assertFalse(step_export_allowed(job))
        for value in ([],None,['not_a_check'],[{}]):
            job=self.job();job['quality']['required_acceptance_checks']=value
            self.assertFalse(step_export_allowed(job))
        for value in ('running','rejected','failed'):
            job=self.job();job['status']=value;self.assertFalse(step_export_allowed(job))

class FacetedResourceLimitTests(unittest.TestCase):
    def test_oversized_faceted_request_preserves_current_project(self):
        import tempfile, json
        from pathlib import Path
        from unittest.mock import MagicMock
        from converter_app.services.mesh_jobs import MeshJobs
        with tempfile.TemporaryDirectory() as directory:
            jobs=MeshJobs(root=Path(directory));jobs.pool.shutdown(wait=True);jobs.pool=MagicMock()
            try:
                source=jobs.create(b'original mesh','mesh.stl');folder=jobs.folder(source['id'])
                source['status']='ready';jobs._write(folder,source);jobs.active=None
                (folder/'source-info.json').write_text(json.dumps({'health':{'triangles':50001}}))
                with self.assertRaisesRegex(ValueError,'Faceted STEP currently supports at most 50,000'):
                    jobs.convert(source['id'],'faceted',.01)
                self.assertEqual(jobs.project()['job_id'],source['id'])
                self.assertEqual((folder/'original.stl').read_bytes(),b'original mesh')
                self.assertEqual(len(list(Path(directory).glob('*/job.json'))),1)
            finally:jobs.close()

class LocalWorkerBootstrapTests(unittest.TestCase):
    def test_local_bootstrap_reaches_worker_without_http_options(self):
        import tempfile, os
        from pathlib import Path
        from unittest.mock import MagicMock, patch
        from converter_app.services.mesh_jobs import MeshJobs
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);bootstrap=root/'local runtime.py';bootstrap.write_text('# local fixture')
            jobs=MeshJobs(root=root/'jobs');jobs.pool.shutdown(wait=True);jobs.pool=MagicMock()
            try:
                job=jobs.create(b'mesh','mesh.stl')
                with patch.dict(os.environ,{'MESH_TO_CAD_CONVERTER_BOOTSTRAP':str(bootstrap)}), patch('converter_app.services.mesh_jobs.subprocess.Popen') as launch, patch('converter_app.services.mesh_jobs.wait_worker',return_value=0):
                    jobs._run(job['id'],'prepare')
                command=launch.call_args.args[0]
                self.assertEqual(command[1:6],['-u',str(bootstrap.resolve()),'--module','recovery.browser_worker','prepare'])
                self.assertEqual(jobs.get(job['id'])['status'],'ready')
            finally:jobs.close()

    def test_missing_local_bootstrap_fails_without_launching_worker(self):
        import tempfile, os
        from pathlib import Path
        from unittest.mock import MagicMock, patch
        from converter_app.services.mesh_jobs import MeshJobs
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);jobs=MeshJobs(root=root/'jobs');jobs.pool.shutdown(wait=True);jobs.pool=MagicMock()
            try:
                job=jobs.create(b'mesh','mesh.stl')
                with patch.dict(os.environ,{'MESH_TO_CAD_CONVERTER_BOOTSTRAP':str(root/'missing.py')}), patch('converter_app.services.mesh_jobs.subprocess.Popen') as launch:
                    jobs._run(job['id'],'prepare')
                launch.assert_not_called()
                self.assertEqual(jobs.get(job['id'])['status'],'failed')
                self.assertIn('bootstrap is missing',jobs.get(job['id'])['error'])
            finally:jobs.close()

if __name__=='__main__':unittest.main()
