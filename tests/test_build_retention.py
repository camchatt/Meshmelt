"""Retention regression checks use disposable release trees, never real builds."""
from pathlib import Path
import importlib.util
import json
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('build_retention', Path(__file__).parents[1] / 'scripts/build_retention.py')
retention = importlib.util.module_from_spec(spec)
spec.loader.exec_module(retention)

class BuildRetentionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve() / 'releases'
        self.root.mkdir()

    def release(self, version, status='built_pending_qualification'):
        folder = self.root / version
        for name in ('build', 'portable/Meshmelt', 'extracted', 'source', 'qualification'):
            (folder / name).mkdir(parents=True, exist_ok=True)
        (folder / 'portable/Meshmelt/Meshmelt.exe').write_bytes(b'exe')
        archive = folder / f'Meshmelt-{version}-preliminary-portable-Windows-x64.zip'
        archive.write_bytes(b'compiled zip')
        manifest = {'version': version, 'status': status, 'package': {'artifacts': [{'filename': archive.name, 'bytes': archive.stat().st_size}]}}
        (folder / 'candidate-manifest.json').write_text(json.dumps(manifest))
        for name in ('source.zip', 'third-party-sources.zip', 'RELEASE-NOTES.md', 'qualification/result.json', 'source/code.py'):
            (folder / name).write_text('keep')
        return folder

    def test_numeric_latest_two_and_history_preserved(self):
        old = self.release('0.1.13-rc.9')
        second = self.release('0.1.13-rc.10')
        current = self.release('0.1.13-rc.11')
        result = retention.cleanup_completed_builds(current, self.root)
        self.assertEqual(result['kept'], [current.name, second.name])
        for name in ('build', 'portable', 'extracted'):
            self.assertFalse((old / name).exists())
        self.assertFalse(list(old.glob('*portable-Windows*.zip')))
        for name in ('source.zip', 'third-party-sources.zip', 'RELEASE-NOTES.md', 'qualification/result.json', 'source/code.py', 'candidate-manifest.json'):
            self.assertTrue((old / name).is_file(), name)
        self.assertTrue((second / 'portable/Meshmelt/Meshmelt.exe').is_file())
        self.assertEqual(retention.cleanup_completed_builds(current, self.root)['removed'], [])

    def test_failed_current_never_evicts(self):
        old = self.release('0.1.13-rc.9')
        self.release('0.1.13-rc.10')
        failed = self.release('0.1.13-rc.11', 'building_private_candidate')
        self.assertEqual(retention.cleanup_completed_builds(failed, self.root)['removed'], [])
        self.assertTrue((old / 'portable').is_dir())

    def test_missing_or_truncated_archive_not_complete(self):
        for index in range(3):
            self.release(f'0.1.13-rc.{index+1}')
        current = self.root / '0.1.13-rc.3'
        archive = next(current.glob('*portable-Windows*.zip'))
        archive.write_bytes(b'bad')
        self.assertEqual(retention.cleanup_completed_builds(current, self.root)['removed'], [])
        archive.unlink()
        self.assertFalse(retention.completed(current))

    def test_custom_output_skips_cleanup(self):
        current = self.release('0.1.13-rc.3')
        self.assertEqual(retention.cleanup_completed_builds(current, self.root / 'elsewhere')['skipped'], 'custom output')

    def test_dry_run_and_previous_materials(self):
        old = self.release('0.1.13-rc.1')
        previous = self.release('0.1.13-rc.2')
        current = self.release('0.1.13-rc.3')
        self.assertTrue(retention.cleanup_completed_builds(current, self.root, dry_run=True)['removed'])
        self.assertTrue((old / 'portable').exists())
        self.assertEqual(retention.previous_portable(self.root, current, Path('fallback')), previous / 'portable/Meshmelt')

    def test_junction_in_deletion_tree_rejected_before_any_deletion(self):
        old = self.release('0.1.13-rc.1')
        self.release('0.1.13-rc.2')
        current = self.release('0.1.13-rc.3')
        outside = self.root.parent / 'other-project'
        outside.mkdir()
        sentinel = outside / 'keep.txt'
        sentinel.write_text('keep')
        link = old / 'build/linked'
        try:
            import _winapi
            _winapi.CreateJunction(str(outside), str(link))
        except (ImportError, AttributeError):
            link.symlink_to(outside, target_is_directory=True)
        self.addCleanup(lambda: link.rmdir() if link.exists() and not link.is_symlink() else link.unlink(missing_ok=True))
        with self.assertRaises(ValueError):
            retention.cleanup_completed_builds(current, self.root)
        self.assertTrue((old / 'portable').exists())
        self.assertEqual(sentinel.read_text(), 'keep')

if __name__ == '__main__':
    unittest.main()
