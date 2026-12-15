import unittest
import numpy as np
from recovery.layered_sections import _fill_bore_section

class BoreSectionTests(unittest.TestCase):
    def test_filling_bore_preserves_concave_outer_rims_and_vertex_order(self):
        left=np.array([[0,-1,.5],[0,-4,.5],[0,-4,.2],[0,-3.7,.1],[0,-3.7,-.1],[0,-4,-.2],[0,-4,-.5],[0,-1,-.5],[0,-1,.5]])
        right=left.copy();right[:,1]*=-1
        for scale,shift in [(1.,np.zeros(3)),(.7,np.array([13.,-9.,4.]))]:
            for reverse in [False,True]:
                loops=[p[::-1]*scale+shift if reverse else p*scale+shift for p in [left,right]];filled=_fill_bore_section(loops[::-1]);self.assertLess(np.linalg.norm(filled[0]-filled[-1]),1e-12)
                for p in np.vstack([left[1:7],right[1:7]])*scale+shift:self.assertLess(np.min(np.linalg.norm(filled-p,axis=1)),1e-12)
                self.assertGreater(np.ptp(filled[:,1]),7.9*scale)
    def test_nonseparated_loops_decline_instead_of_convexifying(self):
        p=np.array([[0,-1,1],[0,1,1],[0,1,-1],[0,-1,-1],[0,-1,1]])
        with self.assertRaises(ValueError):_fill_bore_section([p,p.copy()])
if __name__=='__main__':unittest.main()
