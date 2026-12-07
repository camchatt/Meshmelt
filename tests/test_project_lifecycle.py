import tempfile, unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from converter_app.services.mesh_jobs import MeshJobs, MeshBusyError
class ProjectLifecycleTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.jobs=MeshJobs(root=Path(self.temp.name));self.jobs.pool.shutdown(wait=True);self.jobs.pool=MagicMock()
 def tearDown(self):self.jobs.close();self.temp.cleanup()
 def test_replace_preserves_original_and_rejects_stale_conversion(self):
  old=self.jobs.create(b'original','old.obj');process=MagicMock();process.poll.return_value=None
  self.jobs.process=process;self.jobs.process_job=old['id'];new=self.jobs.create(b'new','new.3mf')
  process.terminate.assert_called_once();self.assertEqual(self.jobs.project()['job_id'],new['id'])
  self.assertEqual((self.jobs.folder(old['id'])/'original.obj').read_bytes(),b'original')
  with self.assertRaises(MeshBusyError):self.jobs.convert(old['id'],'analytic',.01)
  process.poll.return_value=0
 def test_reset_and_restart_do_not_restore_project(self):
  old=self.jobs.create(b'stl','model.stl');self.jobs.new_project();self.assertIsNone(self.jobs.project()['job_id'])
  self.assertTrue((self.jobs.folder(old['id'])/'original.stl').is_file())
  restart=MeshJobs(root=Path(self.temp.name));self.assertIsNone(restart.project()['job_id']);restart.close()
 def test_invalid_extension_keeps_project(self):
  old=self.jobs.create(b'stl','model.stl')
  with self.assertRaises(ValueError):self.jobs.create(b'wrong','file.exe')
  self.assertEqual(self.jobs.project()['job_id'],old['id'])
 def test_cancelled_queue_cannot_clear_new_active(self):
  old=self.jobs.create(b'old','old.stl');new=self.jobs.create(b'new','new.stl')
  with patch('converter_app.services.mesh_jobs.subprocess.Popen') as launch:self.jobs._run(old['id'],'prepare')
  launch.assert_not_called();self.assertEqual(self.jobs.get(old['id'])['status'],'cancelled');self.assertEqual(self.jobs.active,new['id'])

 def test_unresolved_cleanup_blocks_conversion(self):
  import json
  job=self.jobs.create(b'open','open.stl');folder=self.jobs.folder(job['id'])
  job['status']='ready';self.jobs._write(folder,job);self.jobs.active=None
  (folder/'repair-report.json').write_text(json.dumps({'status':'unresolved','changed':False}))
  with self.assertRaisesRegex(ValueError,'repair is incomplete'):self.jobs.convert(job['id'],'analytic',.01)
  self.assertEqual(self.jobs.project()['job_id'],job['id'])

 def test_dense_mesh_remains_available_but_cad_recovery_is_bounded(self):
  import json
  job=self.jobs.create(b'dense','dense.3mf');folder=self.jobs.folder(job['id'])
  job['status']='ready';self.jobs._write(folder,job);self.jobs.active=None
  (folder/'source-info.json').write_text(json.dumps({'health':{'triangles':964158}}))
  with self.assertRaisesRegex(ValueError,'Mesh imported successfully'):self.jobs.convert(job['id'],'analytic',.01)
  self.assertEqual(self.jobs.project()['job_id'],job['id'])
