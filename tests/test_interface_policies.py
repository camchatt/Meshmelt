"""Mode-specific validation and real worker lifecycle regressions."""
import copy
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from recovery.cad_export import PHYSICAL, EXACT_CHECK, apply_validation_policy, classify
from converter_app.services.mesh_jobs import MeshJobs


class ValidationPolicyTests(unittest.TestCase):
    def quality(self):
        checks=dict.fromkeys((*PHYSICAL,'sampled_fidelity_within_target'),True)
        return {'criteria_policy':'source_fidelity','acceptance':{**checks,'accepted':True},
                'required_acceptance_checks':list(checks),'representation':{}}

    def test_exact_check_blocks_only_strict_mesh(self):
        for mode in ('analytic','mesh','faceted'):
            q=self.quality();q['acceptance'][EXACT_CHECK]=False
            apply_validation_policy(q,mode)
            self.assertEqual(q['acceptance'][EXACT_CHECK],False)
            self.assertEqual(EXACT_CHECK in q['required_acceptance_checks'],mode=='mesh')
            self.assertEqual(q['acceptance']['accepted'],mode!='mesh')
            self.assertEqual(classify(q,mode)['allowed'],mode!='mesh')

    def test_existing_exact_only_rejection_can_export_in_smooth(self):
        q=self.quality();q['acceptance'].update(accepted=False,exact_curve_on_surface_valid=False)
        self.assertTrue(classify(q,'analytic')['allowed'])
        self.assertFalse(classify(q,'mesh')['allowed'])

    def test_all_standard_integrity_checks_block_in_every_mode(self):
        for mode in ('analytic','mesh','faceted'):
            for check in PHYSICAL:
                if check==EXACT_CHECK:continue
                q=self.quality();q['acceptance'][check]=False
                # Required lists cannot conceal a failed standard physical check.
                q['required_acceptance_checks'].remove(check)
                apply_validation_policy(q,mode)
                result=classify(q,mode)
                self.assertFalse(result['allowed'],(mode,check))
                self.assertIn(check,result['failed_checks'])
                self.assertIn('.',result['reason'])

    def test_fit_warning_can_export_but_other_declared_failures_block(self):
        q=self.quality();q['acceptance']['sampled_fidelity_within_target']=False
        apply_validation_policy(q,'analytic')
        self.assertTrue(classify(q)['above_tolerance'])
        q['required_acceptance_checks'].append('shared_smooth_boundaries')
        q['acceptance']['shared_smooth_boundaries']=False
        self.assertFalse(classify(q)['allowed'])

    def test_failure_message_identifies_implication_and_action(self):
        q=self.quality();q['acceptance']['valid_complete_solid']=False
        result=classify(q,'analytic')
        self.assertIn('not a valid closed solid',result['reason'])
        self.assertIn('Repair',result['reason'])


class CancellationTests(unittest.TestCase):
    def test_job_scoped_cancel_does_not_stop_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            jobs=MeshJobs(root=Path(tmp));jobs.pool.shutdown(wait=True)
            from unittest.mock import MagicMock
            jobs.pool=MagicMock()
            try:
                first=jobs.create(b'one','one.stl');second=jobs.create(b'two','two.stl')
                jobs.cancel(first['id'])
                self.assertEqual(jobs.active,second['id'])
                self.assertNotIn(second['id'],jobs.cancelled)
            finally:jobs.close()

    def test_real_process_cancellation_retains_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            jobs=MeshJobs(root=Path(tmp));jobs.pool.shutdown(wait=True)
            from unittest.mock import MagicMock
            jobs.pool=MagicMock()
            try:
                job=jobs.create(b'original upload','model.stl')
                process=subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)'])
                jobs.process=process;jobs.process_job=job['id']
                started=time.monotonic();jobs.cancel(job['id'])
                self.assertLess(time.monotonic()-started,6)
                self.assertIsNotNone(process.poll())
                self.assertEqual((jobs.folder(job['id'])/'original.stl').read_bytes(),b'original upload')
            finally:jobs.close()


class StepDownloadFilenameTests(unittest.TestCase):
    def test_source_names_are_preserved_without_paths_or_header_controls(self):
        from converter_app.mesh_routes import step_download_filename
        cases=[('part.stl','part_meshmelt.step'),('Plane Radar v3.stl','Plane Radar v3_meshmelt.step'),
               ('part.rev2.obj','part.rev2_meshmelt.step'),('Vase 花.3mf','Vase 花_meshmelt.step'),
               (r'C:\private\parts\part.v2.stl','part.v2_meshmelt.step'),('/tmp/part.stl','part_meshmelt.step'),
               ('../unsafe.stl','unsafe_meshmelt.step'),('header\r\nname.stl','header__name_meshmelt.step'),
               ('','converted-model_meshmelt.step'),(None,'converted-model_meshmelt.step')]
        for source,expected in cases:
            self.assertEqual(step_download_filename(source),expected)

    def test_step_response_encodes_unicode_and_keeps_internal_artifact_name(self):
        from email.message import Message
        from unittest.mock import MagicMock
        import converter_app.mesh_routes as routes
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);(folder/'candidate.step').write_bytes(b'STEP artifact')
            q=ValidationPolicyTests().quality()
            job={'id':'x','status':'complete','policy':'mesh','name':'Vase.rev2 花.stl','quality':q}
            fake=MagicMock();fake.get.return_value=job;fake.folder.return_value=folder
            with patch.object(routes,'jobs',fake):response=routes.download('x','step')
            header=Message();header['Content-Disposition']=response.headers['content-disposition']
            self.assertEqual(header.get_filename(),'Vase.rev2 花_meshmelt.step')
            self.assertEqual(Path(response.path).name,'candidate.step')
            self.assertEqual(Path(response.path).read_bytes(),b'STEP artifact')


class JobMonitorTests(unittest.TestCase):
    def test_monitor_reports_actual_lifecycle_without_a_deadline(self):
        from unittest.mock import MagicMock
        with tempfile.TemporaryDirectory() as tmp:
            jobs=MeshJobs(root=Path(tmp));jobs.pool.shutdown(wait=True);jobs.pool=MagicMock()
            try:
                created=jobs.create(b'original','model.stl')
                self.assertEqual(created['operation'],'prepare')
                self.assertEqual(jobs.get(created['id'])['monitor']['state'],'starting')
                process=subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)'])
                jobs.process=process;jobs.process_job=created['id']
                active=jobs.get(created['id'])
                self.assertEqual(active['monitor']['state'],'running')
                self.assertLess(abs(active['monitor']['checked_at']-time.time()),2)
                self.assertIsNone(jobs.timeout_seconds)
                jobs.cancel(created['id'])
                self.assertIsNotNone(process.poll())
                self.assertEqual(jobs.get(created['id'])['monitor']['state'],'stopping')
                jobs._run(created['id'],'prepare')
                cancelled=jobs.get(created['id'])
                self.assertEqual(cancelled['status'],'cancelled')
                self.assertEqual(cancelled['operation'],'prepare')
                self.assertEqual(cancelled['monitor']['state'],'idle')
            finally:jobs.close()


class WorkerFailureTests(unittest.TestCase):
    def test_failed_worker_records_clean_specific_error_and_full_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            jobs=MeshJobs(root=Path(tmp))
            try:
                created=jobs.create(b'not an stl','invalid.stl')
                while jobs.active:time.sleep(.05)
                job=jobs.get(created['id'])
                self.assertEqual(job['status'],'failed')
                self.assertIn('No STEP is approved',job['error'])
                self.assertIn('source is preserved',job['error'])
                self.assertNotIn('Traceback',job['error'])
                self.assertIn('Traceback',(jobs.folder(job['id'])/'worker.log').read_text())
                self.assertFalse(job['step_download_ready'])
            finally:jobs.close()


class SerializationPolicyTests(unittest.TestCase):
    def test_smooth_serialization_keeps_exact_diagnostic_without_blocking(self):
        import cadquery as cq
        from types import SimpleNamespace
        from recovery.editability import checked_edit_export
        shape=cq.Workplane('XY').box(2,3,4).val().wrapped
        def analyzer(*args):
            return SimpleNamespace(IsValid=lambda: not (len(args)>=4 and args[3]))
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'candidate.step'
            with patch('OCP.BRepCheck.BRepCheck_Analyzer',side_effect=analyzer):
                imported,report=checked_edit_export(shape,path,require_exact=False)
                self.assertFalse(report['final_raw_exact_valid'])
                self.assertFalse(report['strict_exact_required'])
                self.assertTrue(path.is_file())
                with patch('recovery.curve_consistency.read_normalized_step',side_effect=RuntimeError('exact-only diagnostic')):
                    with self.assertRaisesRegex(RuntimeError,'exact-only'):
                        checked_edit_export(shape,path)

    def test_smooth_serialization_still_blocks_ordinary_invalid_geometry(self):
        import cadquery as cq
        from OCP.BRep import BRep_Builder,BRep_Tool
        from OCP.gp import gp_Vec
        from recovery.occ_tools import edges_of
        from recovery.editability import checked_edit_export
        shape=cq.Workplane('XY').box(2,3,4).val().wrapped
        edge=edges_of(shape)[0]
        curve=BRep_Tool.Curve_s(edge,0.,0.).Translated(gp_Vec(.1,.2,.3))
        BRep_Builder().UpdateEdge(edge,curve,1e-7)
        with tempfile.TemporaryDirectory() as tmp:
            for exact in (False,True):
                with self.assertRaisesRegex(RuntimeError,'not ordinarily valid'):
                    checked_edit_export(shape,Path(tmp)/'invalid.step',require_exact=exact)


class PreviewReadinessTests(unittest.TestCase):
    def test_download_ready_before_delayed_or_failed_preview(self):
        from recovery import browser_worker as worker
        import converter_app.mesh_routes as routes
        from unittest.mock import MagicMock
        with tempfile.TemporaryDirectory() as tmp:
            jobs=MeshJobs(root=Path(tmp));jobs.pool.shutdown(wait=True);jobs.pool=MagicMock()
            try:
                job=jobs.create(b'source marker','mesh.stl');folder=jobs.folder(job['id'])
                (folder/'original.stl').rename(folder/'source.stl')
                job.update(status='running',policy='analytic');jobs._write(folder,job)
                q=ValidationPolicyTests().quality();apply_validation_policy(q,'analytic')
                def convert(source,step,*args,**kwargs):
                    step.write_bytes(b'ISO-10303-21; export marker')
                    return q
                def preview(*args,**kwargs):
                    visible=jobs.get(job['id'])
                    self.assertEqual(visible['status'],'running')
                    self.assertTrue(visible['export_complete'])
                    self.assertTrue(visible['step_download_ready'])
                    self.assertTrue(routes.step_export_allowed(visible))
                    with patch.object(routes,'jobs',jobs):
                        self.assertEqual(Path(routes.download(job['id'],'step').path).read_bytes(),b'ISO-10303-21; export marker')
                    raise RuntimeError('optional renderer failure')
                with patch.object(sys,'argv',['worker','convert',str(folder),'--policy','analytic']),patch.object(worker,'convert_mesh',side_effect=convert),patch('recovery.mesh_intersections.check_source_file',return_value={'passed':True}),patch.object(worker,'candidate_preview',side_effect=preview):
                    self.assertEqual(worker.main(),0)
                self.assertTrue((folder/'preview-error.json').is_file())
                self.assertTrue(jobs.get(job['id'])['step_download_ready'])
                # A cancellation still revokes downloads after export readiness.
                job['status']='cancelled';jobs._write(folder,job)
                self.assertFalse(jobs.get(job['id'])['step_download_ready'])
                self.assertFalse(routes.step_export_allowed(jobs.get(job['id'])))
            finally:jobs.close()


if __name__=='__main__':unittest.main()
