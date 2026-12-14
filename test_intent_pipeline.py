import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from fastapi import HTTPException
from converter_app import mesh_routes
from converter_app.services.mesh_jobs import MeshJobs
from recovery import browser_worker
from recovery.thread_intent import SmoothIntent
from pydantic import ValidationError

INTENT={'thread_pitch_mm':1.5,'head_diameter_mm':16.0,'overall_length_mm':34.8}
COMMON=['valid_complete_solid','manifold_step_topology','manifold_source_topology',
        'source_topology_preserved','source_immutable','has_recovered_curved_faces']


class IntentPipelineTests(unittest.TestCase):
    def test_nonfinite_dimensions_rejected_by_typed_operation_contract(self):
        # NaN/Infinity are not JSON numbers; validate the underlying CLI/model
        # contract directly rather than emitting nonstandard HTTP JSON.
        for value in (float('nan'),float('inf'),float('-inf')):
            with self.assertRaises(ValidationError):
                SmoothIntent.model_validate({**INTENT,'thread_pitch_mm':value})

    def test_job_branch_and_worker_command_preserve_confirmed_intent_and_source(self):
        with tempfile.TemporaryDirectory() as temp:
            jobs=MeshJobs(root=Path(temp)/'jobs')
            try:
                jobs.pool.submit=MagicMock()
                source=jobs.create(b'original immutable test bytes','test.stl')
                # Stand in for prepare: immutable upload and effective STL are separate.
                (jobs.folder(source['id'])/'source.stl').write_bytes(b'prepared working test bytes')
                source['status']='ready';jobs._write(jobs.folder(source['id']),source);jobs.active=None
                candidate=jobs.convert(source['id'],'analytic',.01,intent=INTENT)
                self.assertNotEqual(source['id'],candidate['id'])
                self.assertEqual(candidate['intent'],INTENT)
                process=MagicMock()
                with patch('converter_app.services.mesh_jobs.subprocess.Popen',return_value=process) as spawn, patch('converter_app.services.mesh_jobs.wait_worker',return_value=0):
                    jobs._run(candidate['id'],'convert')
                args=spawn.call_args.args[0]
                self.assertEqual(json.loads(args[args.index('--intent-json')+1]),INTENT)
                self.assertEqual((jobs.folder(source['id'])/'original.stl').read_bytes(),b'original immutable test bytes')
                self.assertEqual((jobs.folder(candidate['id'])/'original.stl').read_bytes(),b'original immutable test bytes')
                self.assertEqual((jobs.folder(candidate['id'])/'source.stl').read_bytes(),b'prepared working test bytes')
                self.assertEqual(jobs.get(candidate['id'])['intent'],INTENT)
            finally:jobs.close()

    def test_worker_cli_validates_and_passes_intent_to_conversion(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)/'candidate';folder.mkdir()
            (folder/'candidate.step').write_bytes(b'converter stub artifact')
            args=['worker','convert',str(folder),'--policy','analytic','--intent-json',json.dumps(INTENT)]
            with patch.object(sys,'argv',args), patch('recovery.mesh_intersections.check_source_file',return_value={'passed':True}), patch.object(browser_worker,'convert_mesh',return_value={'acceptance':{'accepted':True}}) as convert, patch.object(browser_worker,'candidate_preview'), patch.object(browser_worker,'progress'):
                self.assertEqual(browser_worker.main(),0)
            self.assertEqual(convert.call_args.kwargs['intent'],INTENT)

    def test_unsupported_result_retains_report_without_preview_or_step(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)/'candidate';folder.mkdir()
            args=['worker','convert',str(folder),'--policy','analytic','--intent-json',json.dumps(INTENT)]
            quality={'acceptance':{'accepted':False},'criteria_policy':'smooth_user_intent',
                     'reconstruction':{'status':'unsupported','message':'No supported repeating thread was measured.'}}
            with patch.object(sys,'argv',args), patch('recovery.mesh_intersections.check_source_file',return_value={'passed':True}), patch.object(browser_worker,'convert_mesh',return_value=quality), patch.object(browser_worker,'candidate_preview') as preview, patch.object(browser_worker,'progress') as progress:
                self.assertEqual(browser_worker.main(),2)
                preview.assert_not_called()
                self.assertEqual(progress.call_args.args[1],'unsupported')
            self.assertFalse((folder/'candidate.step').exists())
            self.assertEqual(json.loads((folder/'candidate.evaluation.json').read_text()),quality)

    def test_crossing_preflight_blocks_worker_before_conversion(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)/'candidate';folder.mkdir()
            args=['worker','convert',str(folder),'--policy','analytic']
            with patch.object(sys,'argv',args), patch('recovery.mesh_intersections.check_source_file',return_value={'passed':False,'message':'Surface crossings detected'}), patch.object(browser_worker,'convert_mesh') as convert, patch.object(browser_worker,'candidate_preview') as preview:
                with self.assertRaisesRegex(ValueError,'Surface crossings detected'):browser_worker.main()
                convert.assert_not_called();preview.assert_not_called()
            self.assertFalse((folder/'candidate.step').exists())


class StepExportTests(unittest.TestCase):
    def job(self,intent_mode=False):
        checks={key:True for key in COMMON};checks['accepted']=True
        checks['sampled_fidelity_within_target']=not intent_mode
        if not intent_mode:checks['exact_curve_on_surface_valid']=True
        job={'status':'complete','quality':{'acceptance':checks}}
        if intent_mode:
            job['intent']=copy.deepcopy(INTENT)
            checks['exact_curve_on_surface_valid']=True
            checks.update(user_dimensions_satisfied=True,thread_feature_evidence_supported=True,native_curve_on_surface_within_bound=True)
            job['quality'].update(criteria_policy='smooth_user_intent',required_acceptance_checks=COMMON+['user_dimensions_satisfied','thread_feature_evidence_supported','native_curve_on_surface_within_bound'])
        return job

    def test_source_and_explicit_intent_use_distinct_declared_criteria(self):
        self.assertTrue(mesh_routes.step_export_allowed(self.job()))
        intent_job=self.job(True)
        self.assertFalse(intent_job['quality']['acceptance']['sampled_fidelity_within_target'])
        # Raw STEP parameter correspondence remains a diagnostic. The declared
        # native geometric consistency bound is mandatory and independently checked.
        intent_job['quality']['acceptance']['exact_curve_on_surface_valid']=False
        self.assertFalse(mesh_routes.step_export_allowed(intent_job))
        intent_job['quality']['acceptance']['exact_curve_on_surface_valid']=True
        self.assertTrue(mesh_routes.step_export_allowed(intent_job))
        intent_job['quality']['acceptance']['user_dimensions_satisfied']=False
        self.assertFalse(mesh_routes.step_export_allowed(intent_job))

    def test_strict_validation_stays_separate_from_warning_downloads(self):
        cases=[]
        for status in ('running','rejected','failed'):
            job=self.job();job['status']=status;cases.append(job)
        job=self.job();job['quality']['acceptance']['has_recovered_curved_faces']=False;cases.append(job)
        job=self.job();job['quality']['acceptance']['sampled_fidelity_within_target']=False;cases.append(job)
        job=self.job(True);job.pop('intent');cases.append(job)
        job=self.job(True);job['quality'].pop('required_acceptance_checks');cases.append(job)
        job=self.job(True);job['quality']['acceptance']['native_curve_on_surface_within_bound']=False;cases.append(job)
        job=self.job(True);job['quality']['acceptance'].pop('native_curve_on_surface_within_bound');cases.append(job)
        for job in cases:
            self.assertFalse(mesh_routes.step_export_allowed(job))
            service=MagicMock();service.get.return_value=job
            if job['status'] in ('running','failed'):
                with patch.object(mesh_routes,'jobs',service),self.assertRaises(HTTPException) as error:
                    mesh_routes.download('candidate','step')
                self.assertEqual(error.exception.status_code,409)
            else:
                # Finished artifacts remain downloadable without claiming validation.
                with patch.object(mesh_routes,'jobs',service):
                    response=mesh_routes.download('candidate','step')
                self.assertEqual(response.status_code,200)


if __name__=='__main__':unittest.main()
