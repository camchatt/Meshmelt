"""Fair surface reconstruction must retain material and features to export."""
import unittest
from recovery.cad_export import classify,PHYSICAL

class FairExportTests(unittest.TestCase):
    def quality(self):
        checks={k:True for k in PHYSICAL}
        checks.update(recovered_regions_preserved=True,source_features_preserved=True,positive_section_thickness=True,nonintersecting_sampled_sections=True,shared_smooth_boundaries=True,sampled_fidelity_within_target=False,accepted=False)
        return {'representation':{'classification':'general_smooth_fair_regions'},'acceptance':checks,'required_acceptance_checks':list(checks)}
    def test_fit_only_miss_remains_reviewable(self):
        self.assertTrue(classify(self.quality())['allowed'])
    def test_valid_solid_with_dropped_region_cannot_export(self):
        q=self.quality();q['acceptance']['recovered_regions_preserved']=False
        self.assertFalse(classify(q)['allowed'])
    def test_missing_feature_check_cannot_be_hidden_by_required_list(self):
        q=self.quality();del q['acceptance']['source_features_preserved'];q['required_acceptance_checks'].remove('source_features_preserved');q['acceptance']['accepted']=True
        self.assertFalse(classify(q)['allowed'])
    def test_thickness_crossing_or_broken_smooth_join_blocks(self):
        for key in ['positive_section_thickness','nonintersecting_sampled_sections','shared_smooth_boundaries']:
            with self.subTest(key=key):
                q=self.quality();q['acceptance'][key]=False;self.assertFalse(classify(q)['allowed'])

if __name__=='__main__':unittest.main()
