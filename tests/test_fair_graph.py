import unittest
import numpy as np
from recovery.fair_graph import fit_graph

class FairGraphTests(unittest.TestCase):
    def test_physical_xy_correspondence_and_noise_suppression(self):
        x,y=np.meshgrid(np.linspace(0,100,101),np.linspace(-10,10,31),indexing='ij')
        truth=.001*(x-50)**2+.02*y
        noise=.06*np.sin(2*np.pi*x/2.5)*np.cos(2*np.pi*y/2)
        samples=np.c_[x.ravel(),y.ravel(),(truth+noise).ravel()]
        graph,report=fit_graph(samples,(20,2),(3,1),100.)
        values=graph.evaluate(samples[:,:2]);np.testing.assert_allclose(values[:,:2],samples[:,:2])
        self.assertLess(np.sqrt(np.mean((values[:,2]-truth.ravel())**2)),.01)
        self.assertEqual(report['source_samples_removed'],0)
        self.assertEqual(report['pole_count'],40)
    def test_finite_graph_and_dimensions_rejected(self):
        with self.assertRaises(ValueError):fit_graph(np.zeros((20,3)))
    def test_occ_support_matches_numeric_graph(self):
        x,y=np.meshgrid(np.linspace(0,30,20),np.linspace(0,10,10),indexing='ij')
        samples=np.c_[x.ravel(),y.ravel(),(.1*x+.02*y*y).ravel()]
        graph,_=fit_graph(samples,(10,5),(3,3),.01);surface=graph.to_occ()
        for u,v in [(.1,.3),(.5,.5),(.9,.7)]:
            xy=graph.bounds[0]+[u,v]*np.ptp(graph.bounds,axis=0);p=surface.Value(u,v)
            np.testing.assert_allclose([p.X(),p.Y(),p.Z()],graph.evaluate([xy])[0],atol=1e-9)

if __name__=='__main__':unittest.main()
