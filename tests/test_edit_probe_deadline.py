import subprocess,sys,tempfile,time,unittest
from pathlib import Path
from scripts.verify_candidate_workflow import run_probe_command

class EditProbeDeadlineTests(unittest.TestCase):
    def test_worker_deadline_terminates_own_process_tree(self):
        with tempfile.TemporaryDirectory() as directory:
            started=time.monotonic()
            with (Path(directory)/'log').open('wb') as log:
                with self.assertRaises(TimeoutError):run_probe_command([sys.executable,'-c','import time; time.sleep(30)'],log,.2)
            self.assertLess(time.monotonic()-started,15)

    def test_completed_worker_preserves_exit_status(self):
        with tempfile.TemporaryDirectory() as directory:
            with (Path(directory)/'log').open('wb') as log:
                self.assertEqual(run_probe_command([sys.executable,'-c','raise SystemExit(7)'],log,10),7)

if __name__=='__main__':unittest.main()
