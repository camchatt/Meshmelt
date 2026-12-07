import unittest
from collections import Counter
from unittest.mock import patch
import numpy as np
import trimesh
import mesh2cad.segment as module
from mesh2cad.fit import fit_revolution,revolution_axes


class SegmentReuseTests(unittest.TestCase):
    def test_prepared_axis_starts_preserve_primitive_fit(self):
        angle=np.linspace(0,2*np.pi,24,endpoint=False)
        P=np.vstack([np.c_[5*np.cos(angle),5*np.sin(angle),np.full(24,z)] for z in (0,4,8)])
        C=P.copy();N=np.c_[C[:,0]/5,C[:,1]/5,np.zeros(len(C))];W=np.ones(len(C))
        axes=revolution_axes(C,N,W,extra_dirs=[np.array([0.,0.,1.])])
        for kind in ('cylinder','cone','torus'):
            with np.errstate(all='ignore'):
                direct=fit_revolution(kind,P,C,N,W,extra_dirs=[np.array([0.,0.,1.])])
                reused=fit_revolution(kind,P,C,N,W,prepared_axes=axes)
            self.assertEqual(direct is None,reused is None)
            if direct is not None:np.testing.assert_array_equal(direct.dist(P),reused.dist(P))

    def test_candidate_reuses_each_unchanged_patch_test(self):
        seg=module.Segmenter(trimesh.creation.cylinder(radius=5,height=8,sections=32))
        seg.known_axes=[];seg.main_dirs=seg._main_dirs()
        free=np.ones(seg.np,dtype=bool)
        groups=[g for s in range(seg.np) for g in seg._seed_groups(s,free)]
        count=Counter();original=seg._fits
        def tracked(prim,sign,p,*args,**kwargs):
            count[(prim,sign,p)]+=1
            return original(prim,sign,p,*args,**kwargs)
        success=False
        for group in groups:
            count.clear()
            with patch.object(seg,'_fits',tracked):result=seg._try_kind('cylinder',group,free)
            self.assertTrue(all(n==1 for n in count.values()))
            if result is not None:
                success=True
                self.assertAlmostEqual(result[0].R,5.,places=6)
                break
        self.assertTrue(success)

if __name__=='__main__':unittest.main()
