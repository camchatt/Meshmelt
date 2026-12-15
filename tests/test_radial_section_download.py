import unittest
from recovery.cad_export import PHYSICAL, classify


class TestRadialSectionDownload(unittest.TestCase):
    def setUp(self):
        checks = dict.fromkeys(PHYSICAL, True)
        checks['sampled_fidelity_within_target'] = False
        self.quality = {
            'acceptance': {**checks, 'accepted': False},
            'required_acceptance_checks': list(checks),
            'reconstruction': {'strategy': 'section_fit', 'method': 'radial_section_vessel'},
        }

    def test_old_radial_result_requires_new_contact_check(self):
        self.assertFalse(classify(self.quality)['allowed'])

    def test_confirmed_or_incomplete_contact_check_blocks_fit_warning(self):
        self.quality['acceptance']['cad_surface_contact_screen_passed'] = True
        for status, complete in [('confirmed_contact', False), ('inconclusive', False)]:
            self.quality['cad_surface_contact_screen'] = {'passed': False, 'complete': complete, 'status': status}
            self.assertFalse(classify(self.quality)['allowed'])

    def test_finished_contact_check_allows_fit_only_warning(self):
        self.quality['acceptance']['cad_surface_contact_screen_passed'] = True
        self.quality['cad_surface_contact_screen'] = {
            'passed': True, 'complete': True, 'status': 'no_contacts_detected', 'confirmed_contacts': [],
        }
        result = classify(self.quality)
        self.assertTrue(result['allowed'])
        self.assertTrue(result['above_tolerance'])
