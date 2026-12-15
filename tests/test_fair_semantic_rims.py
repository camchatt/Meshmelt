"""Independent smooth-profile fixtures for semantic rim support construction."""
import unittest
import numpy as np
from recovery.fair_graph import FairGraph
from recovery.fair_layered import physical_graph
from recovery.semantic_rims import fit_strips,solid_from_strips,outer_arc,local_end_supports,support_quality

class SemanticRimTests(unittest.TestCase):
    def fixture(self,scale=1.,shift=(0.,0.,0.)):
        shift=np.array(shift);length=40*scale;width=8*scale;height=1.2*scale;radius=.18*scale
        bounds=np.array([[shift[0],shift[1]-width/2],[shift[0]+length,shift[1]+width/2]])
        z=shift[2]+.15*scale*np.sin(np.linspace(0,2*np.pi,16));top=physical_graph(FairGraph(np.repeat((z+height/2)[:,None],2,axis=1),bounds,(3,1)));bottom=physical_graph(FairGraph(np.repeat((z-height/2)[:,None],2,axis=1),bounds,(3,1)))
        xs=np.linspace(bounds[0,0],bounds[1,0],161);profiles=[]
        for x in xs:
            center=(top.Value(float(x),float(shift[1])).Z()+bottom.Value(float(x),float(shift[1])).Z())/2;points=[]
            for cy,cz,a in [(width/2-radius,height/2-radius,0),(-width/2+radius,height/2-radius,90),(-width/2+radius,-height/2+radius,180),(width/2-radius,-height/2+radius,270)]:
                theta=np.radians(np.linspace(a,a+90,17));points.extend(np.c_[np.full(len(theta),x),shift[1]+cy+radius*np.cos(theta),center+cz+radius*np.sin(theta)])
            p=np.array(points);profiles.append(np.vstack([p,p[0]]))
        return xs,profiles,top,bottom
    def test_shifted_scaled_rounded_regions_share_tangents_and_close(self):
        for scale,shift in [(1.,(0.,0.,0.)),(.7,(13.,-9.,4.))]:
            with self.subTest(scale=scale):
                x,p,t,b=self.fixture(scale,shift);surfaces,report=fit_strips(x,p,t,b);q=report['surface_quality']
                self.assertEqual(q['sampled_self_intersecting_sections'],[]);self.assertGreater(q['minimum_sampled_cap_thickness_mm'],scale)
                self.assertLess(q['shared_boundary_max_gap_mm'],1e-8);self.assertLess(q['shared_normal_angle_max_deg'],1e-4)
                shape,checks=solid_from_strips(surfaces);self.assertTrue(checks['closed_solid']);self.assertEqual(checks['solids'],1)
    def test_local_end_support_preserves_middle_and_longitudinal_tangent(self):
        from OCP.gp import gp_Pnt,gp_Vec
        x,p,t,b=self.fixture();surfaces,_=fit_strips(x,p,t,b);local,report=local_end_supports(surfaces,p,[float(x[0])]);cut=report['end_transition_ranges_mm'][0][1]
        for original,repaired in zip(surfaces,local):
            for v in np.linspace(0,1,9):
                self.assertLess(original.Value(float(x[len(x)//2]),float(v)).Distance(repaired.Value(float(x[len(x)//2]),float(v))),1e-10)
                for patch in repaired.parts[:2]:
                    point=gp_Pnt();du=gp_Vec();dv=gp_Vec();patch.D1(cut,float(v),point,du,dv)
                    expected=gp_Pnt();eu=gp_Vec();ev=gp_Vec();original.D1(cut,float(v),expected,eu,ev)
                    self.assertLess(point.Distance(expected),1e-8);self.assertLess(du.Subtracted(eu).Magnitude(),1e-8)
        q=support_quality(local,p);self.assertEqual(q['sampled_self_intersecting_sections'],[]);self.assertLess(q['shared_normal_angle_max_deg'],1e-4)
        _,checks=solid_from_strips(local);self.assertTrue(checks['closed_solid'])
    def test_flat_outer_wall_anchor_uses_geometric_midpoint(self):
        for scale,shift in [(1.,np.zeros(3)),(.7,np.array([13.,-9.,4.]))]:
            p=np.array([[0,-4,1],[0,4,1],[0,4,-1],[0,-4,-1]],float)*scale+shift
            expected=None
            for reverse in [False,True]:
                for offset in range(4):
                    q=np.roll(p[::-1] if reverse else p,offset,axis=0);q=np.vstack([q,q[0]])
                    arc,_=outer_arc(q,shift[1]-3*scale,0,129,True)
                    np.testing.assert_allclose(arc[96],shift+[0,-4*scale,0],atol=1e-10)
                    if expected is not None:np.testing.assert_allclose(arc,expected,atol=1e-10)
                    expected=arc

    def test_outer_arc_rejects_wrong_boundary(self):
        _,p,_,_=self.fixture()
        with self.assertRaises(ValueError):outer_arc(p[0],100.,0)
    def test_region_split_is_invariant_to_section_vertex_order(self):
        _,p,_,_=self.fixture();a,_=outer_arc(p[0],-3.,0);b,_=outer_arc(p[0][::-1],-3.,0)
        np.testing.assert_allclose(a,b,atol=1e-10)

if __name__=='__main__':unittest.main()

