"""Release gates must reject hidden per-model regressions and incomplete evidence."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from scripts.qualify_reverse_engineering import qualify, PHYSICAL, PROTOCOL


class QualificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = {'cases': [], 'ruler_timing': {
            'machine_id': 'same-machine', 'scope': 'inspect_through_preview',
            'baseline_build': 'baseline', 'candidate_build': 'candidate',
            'baseline_seconds': [10, 11, 12], 'candidate_seconds': [10, 11, 12]},
            'package_checks': dict.fromkeys(('source_frozen_parity', 'standalone_runtime',
                                             'cpu_conversion', 'integrated_graphics_preview'), True)}
        for cid, family in [('body1', None), ('vase', None), ('lotus', None), ('ruler', None),
                            ('bolt', None), ('new-vessel', 'vessel'),
                            ('new-enclosure', 'mechanical_enclosure'), ('new-mixed', 'mixed_curved_planar')]:
            self.add_case(cid, family)

    def write(self, name, value):
        (self.root / name).write_text(json.dumps(value), encoding='utf-8')
        return name

    def add_case(self, cid, family):
        source, step = self.root / (cid + '.stl'), self.root / (cid + '.step')
        source.write_bytes(cid.encode()); step.write_bytes((cid + '-STEP').encode())
        sh = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
        metrics = dict(mesh_to_step_max_with_proxy_bound_mm=1.5, step_to_mesh_max_with_proxy_bound_mm=.2)
        metrics.update({k: 'same-protocol' for k in PROTOCOL})
        metrics.update({k: {'p95_mm': .1, 'p99_mm': .2}
                        for k in ('mesh_to_step_proxy', 'step_surface_to_mesh')})
        report = {'source_sha256': sh(source), 'step_sha256': sh(step), 'fidelity': metrics,
                  'acceptance': dict.fromkeys(PHYSICAL, True), 'step_quality': {'topology': {'faces': 8}}}
        report['acceptance'].update(accepted=False, sampled_fidelity_within_target=False)
        baseline = copy.deepcopy(report); baseline['step_quality']['topology']['faces'] = 9
        baseline_step = self.root / (cid + '-baseline.step'); baseline_step.write_bytes((cid + '-BASELINE').encode())
        baseline['step_sha256'] = sh(baseline_step)
        evidence = self.root / (cid + '-native.txt'); evidence.write_text('native evidence')
        review = {'step_sha256': sh(step), 'evidence': [{'path': evidence.name, 'sha256': sh(evidence)}]}
        review.update(dict.fromkeys(('smoothness_preserved', 'features_preserved',
                                    'dimensions_preserved', 'native_edit_passed'), True))
        row = {'id': cid, 'source': source.name, 'step': step.name,
               'evaluation': self.write(cid + '.json', report),
               'baseline_evaluation': self.write(cid + '-baseline.json', baseline), 'baseline_step': baseline_step.name,
               'job': self.write(cid + '-job.json', {'quality': report, 'policy': 'analytic', 'strategy': 'auto',
                    'candidate_preview_ready': True, 'step_download_ready': True}),
               'review': self.write(cid + '-review.json', review)}
        if family:
            row.update(held_out=True, family=family, selected_before_run=True)
        self.manifest['cases'].append(row)

    def test_fit_warning_is_not_a_global_rejection(self):
        self.assertTrue(qualify(self.manifest, self.root)['passed'])

    def test_fewer_faces_cannot_hide_fit_regression(self):
        path = self.root / 'vase.json'; q = json.loads(path.read_text())
        q['fidelity']['mesh_to_step_max_with_proxy_bound_mm'] = 1.6
        q['step_quality']['topology']['faces'] = 2
        self.write(path.name, q)
        result = qualify(self.manifest, self.root)
        self.assertFalse(result['passed']); self.assertIn('vase: fit regression', ' '.join(result['failures']))

    def test_stale_artifact_cannot_reuse_evidence(self):
        (self.root / 'body1.step').write_bytes(b'changed')
        self.assertFalse(qualify(self.manifest, self.root)['passed'])

    def test_canonical_baseline_cannot_be_silently_replaced(self):
        (self.root / 'vase-baseline.step').write_bytes(b'replaced')
        self.assertFalse(qualify(self.manifest, self.root)['passed'])

    def test_canonical_case_cannot_count_as_unseen(self):
        self.manifest['cases'][0].update(held_out=True, family='vessel', selected_before_run=True)
        self.assertFalse(qualify(self.manifest, self.root)['passed'])

    def test_incomparable_measurement_protocol_is_blocked(self):
        q = json.loads((self.root / 'ruler.json').read_text()); q['fidelity']['seed'] = [999]
        self.write('ruler.json', q)
        self.assertFalse(qualify(self.manifest, self.root)['passed'])

    def test_engine_only_timing_is_blocked(self):
        self.manifest['ruler_timing']['scope'] = 'engine_only'
        self.assertFalse(qualify(self.manifest, self.root)['passed'])

    def test_failed_extra_topology_check_cannot_be_ignored(self):
        q = json.loads((self.root / 'body1.json').read_text())
        q['acceptance']['cad_surface_contact_screen_passed'] = False
        self.write('body1.json', q)
        self.assertFalse(qualify(self.manifest, self.root)['passed'])

    def test_existing_explicit_canonical_request_is_preserved(self):
        row = next(r for r in self.manifest['cases'] if r['id'] == 'bolt')
        intent = {'thread_pitch_mm': 1.5}
        row['expected_request'] = {'policy': 'analytic', 'strategy': 'auto', 'intent': intent}
        job = json.loads((self.root / row['job']).read_text()); job['intent'] = intent
        self.write(row['job'], job)
        self.assertTrue(qualify(self.manifest, self.root)['passed'])
        row['id'] = 'body1'
        self.assertFalse(qualify(self.manifest, self.root)['passed'])

    def test_empty_evidence_fails_closed(self):
        self.assertFalse(qualify({}, self.root)['passed'])


if __name__ == '__main__':
    unittest.main()
