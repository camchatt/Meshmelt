"""Joint intersection polishing uses unchanged supports and strict geometry."""
import unittest
import numpy as np
from recovery.fair_regions import fit_regions
from recovery.surface_intersections import _fit_curve,_polish_joint

class FairIntersectionTests(unittest.TestCase):
    def test_joint_polish_removes_mismatch_without_surface_changes(self):
        from OCP.Geom import Geom_Plane
        from OCP.gp import gp_Pln,gp_Pnt,gp_Dir
        x,y=np.meshgrid(np.linspace(-1,1,17),np.linspace(1,4,17),indexing='ij');points=np.c_[x.ravel(),y.ravel(),(.2*x*x+.1*y*y).ravel()]
        graph,_=fit_regions(points,np.array([[-1,1],[1,4]]),spacing=(2,3),bending=0);surface=graph.to_occ();original=graph.z.copy();plane=Geom_Plane(gp_Pln(gp_Pnt(0,0,.7),gp_Dir(0,-.05,1)))
        axes=plane.Pln().Position();origin=plane.Location();ox=np.array([origin.X(),origin.Y(),origin.Z()]);xd=axes.XDirection();yd=axes.YDirection();xx=np.array([xd.X(),xd.Y(),xd.Z()]);yy=np.array([yd.X(),yd.Y(),yd.Z()])
        ts=np.linspace(0,1,65);xs=-.8+1.6*ts;ys=(.05+np.sqrt(.05**2-4*.1*(.2*xs*xs-.7)))/.2;true=np.c_[xs,ys,.7+.05*ys];pa=_fit_curve(ts,np.c_[xs,ys+3e-5*np.sin(ts*8)]);pb=_fit_curve(ts,np.c_[(true-ox)@xx,(true-ox)@yy]);curve,ca,cb=_polish_joint(surface,plane,pa,pb,0,1)
        for t in np.linspace(0,1,257):
            p=curve.Value(float(t));a=ca.Value(float(t));b=cb.Value(float(t));self.assertLess(p.Distance(surface.Value(a.X(),a.Y())),1e-7);self.assertLess(p.Distance(plane.Value(b.X(),b.Y())),1e-7)
        np.testing.assert_array_equal(graph.z,original)
        self.assertLess(curve.NbPoles(),500)

if __name__=='__main__':unittest.main()
