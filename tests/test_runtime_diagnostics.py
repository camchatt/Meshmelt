import os
import unittest
from pathlib import Path
from unittest.mock import patch
from converter_app import runtime_diagnostics as diagnostics


class RuntimeDiagnosticsTests(unittest.TestCase):
    def test_record_excludes_unrelated_environment_and_identifies_worker(self):
        with patch.dict(os.environ, {'SECRET_TEST_TOKEN': 'do-not-record', 'OPENBLAS_NUM_THREADS': '2'}):
            record = diagnostics.runtime_record('convert')
        self.assertEqual(record['worker_pid'], os.getpid())
        self.assertEqual(record['thread_environment']['OPENBLAS_NUM_THREADS'], '2')
        self.assertNotIn('do-not-record', repr(record))
        self.assertTrue(record['python_version'])
        self.assertTrue(record['numpy_version'])

    def test_stage_has_distinct_wall_and_cpu_clocks(self):
        with patch.object(diagnostics.time, 'perf_counter', return_value=diagnostics._STARTED_WALL + 10), patch.object(diagnostics.time, 'process_time', return_value=diagnostics._STARTED_CPU + 2):
            record = diagnostics.stage_metrics()
        self.assertEqual(record['worker_elapsed_seconds'], 10)
        self.assertEqual(record['worker_cpu_seconds'], 2)

    def test_progress_preserves_stage_contract_and_adds_metrics(self):
        from recovery import browser_worker
        with patch.object(browser_worker, 'write') as write, patch('builtins.print') as log:
            browser_worker.progress(Path('test-job'), 'fit', 'Fitting surfaces')
        path, record = write.call_args.args
        self.assertEqual(path, Path('test-job/progress.json'))
        self.assertEqual(record['stage'], 'fit')
        self.assertEqual(record['message'], 'Fitting surfaces')
        self.assertIn('updated_at', record)
        self.assertIn('worker_cpu_seconds', record)
        self.assertIn('worker_elapsed_seconds', record)
        self.assertIn('cpu=', log.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
