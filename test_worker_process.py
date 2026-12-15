import os
import subprocess
import sys
import tempfile
import unittest
import types
from pathlib import Path
from unittest.mock import patch
from converter_app.services.worker_process import configured_timeout, event, wait_worker


class WorkerProcessTests(unittest.TestCase):
    def test_frozen_worker_missing_streams_use_downloadable_log(self):
        from converter_app import desktop
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            worker=types.ModuleType('recovery.browser_worker')
            def worker_main():
                print('live frozen stage',flush=True)
                print('worker failure detail',file=sys.stderr,flush=True)
                return 0
            worker.main=worker_main
            stream=None
            with patch.object(sys,'argv',['Meshmelt.exe','--geometry-worker','convert',tmp]),patch.object(sys,'stdout',None),patch.object(sys,'stderr',None),patch.dict(sys.modules,{'recovery.browser_worker':worker}):
                try:
                    self.assertEqual(desktop.main(),0)
                    stream=sys.stdout
                    self.assertIn('live frozen stage',(folder/'worker.log').read_text())
                    self.assertIn('worker failure detail',(folder/'worker.log').read_text())
                finally:
                    if stream:stream.close()
            self.assertFalse((folder/'worker-python.log').exists())

    def test_legacy_configuration_cannot_enable_deadlines(self):
        for value in (None, 0, .01, 1800, -1, float('nan'), float('inf')):
            with patch.dict(os.environ, {'MESH_TO_CAD_JOB_TIMEOUT_SECONDS': '1'}):
                self.assertIsNone(configured_timeout(value))

    def test_live_output_and_monitoring_continue_past_old_deadline(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            (folder/'progress.json').write_text('{"stage":"build_faces","message":"Test face"}')
            with (folder/'worker.log').open('ab',buffering=0) as log:
                event(log,'START','test')
                process=subprocess.Popen([sys.executable,'-u','-c',"import time;print('before long operation',flush=True);time.sleep(.5)"],stdout=log,stderr=subprocess.STDOUT)
                self.assertEqual(wait_worker(process,folder,log,.01,heartbeat=.05),0)
            output=(folder/'worker.log').read_text()
            self.assertIn('before long operation',output)
            self.assertIn('RUNNING',output)
            self.assertNotIn('TIMEOUT',output)
            self.assertEqual(process.poll(),0)

    def test_no_deadline_and_exit_logging(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            with (folder/'worker.log').open('ab',buffering=0) as log:
                process=subprocess.Popen([sys.executable,'-c','raise SystemExit(2)'],stdout=log,stderr=subprocess.STDOUT)
                self.assertEqual(wait_worker(process,folder,log,None),2)
            self.assertIn('EXIT: code=2',(folder/'worker.log').read_text())

if __name__=='__main__':unittest.main()
