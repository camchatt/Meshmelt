import unittest
import numpy as np
from OCP.gp import gp_Pnt,gp_Vec
from recovery.semantic_rims import _occ
from recovery.fair_overlap_charts import fit_overlap_charts,atlas_parts

class OverlapChartsTests(unittest.TestCase):
    def test_original_basis_perimeter_correction_is_absorbed_exactly(self):
        from recovery.fair_overlap_charts import make_chart,absorb_matching_corrections
        knots=np.r_[[-3.]*4,[-2.,-1.,0.,1.,2.],[3.]*4];gx=np.array([np.mean(knots[i+1:i+4]) for i in range(len(knots)-4)]);p=np.array([[[x,y,0.] for y in np.linspace(-4,4,4)] for x in gx]);surface=_occ(p,knots,np.r_[[0.]*4,[1.]*4]);chart=make_chart(surface,{'bounds':[-3,3,0,1],'spacing':[1e6,1e6],'free_outer_v':True});delta=np.zeros(p.shape[:2]);delta.ravel()[chart['free']]=np.linspace(-.08,.07,len(chart['free']));chart['delta']=delta;corrected,remaining,report=absorb_matching_corrections(surface,[chart]);self.assertEqual(remaining,[]);self.assertEqual(report['coefficients_absorbed_without_new_global_knots'],len(chart['free']));expected=p.copy();expected[:,:,2]+=delta;truth=_occ(expected,knots,np.r_[[0.]*4,[1.]*4])
        for u in np.linspace(-3,3,21):
            for v in [0.,.5,1.]:
                a=gp_Pnt();b=gp_Pnt();au=gp_Vec();av=gp_Vec();bu=gp_Vec();bv=gp_Vec();corrected.D1(float(u),v,a,au,av);truth.D1(float(u),v,b,bu,bv);self.assertLess(a.Distance(b),1e-12);self.assertLess(au.Subtracted(bu).Magnitude(),1e-12);self.assertLess(av.Subtracted(bv).Magnitude(),1e-12)

    def test_overlapping_curved_error_region_and_exact_atlas(self):
        for scale,shift in [(1.,np.zeros(3)),(.7,np.array([43.,-8.,5.]))]:
            us=np.linspace(-3,3,4)*scale+shift[0];ys=np.linspace(-4,4,4)*scale+shift[1];p=np.array([[[x,y,shift[2]] for y in ys] for x in us]);surface=_occ(p,np.r_[[us[0]]*4,[us[-1]]*4],np.r_[[0.]*4,[1.]*4]);boxes=[[-2,.5,.1,.65],[-.5,2,.35,.9]]
            def truth(x,v):
                z=np.zeros(np.broadcast(x,v).shape)
                for a,b,c,d in boxes:z-=.3*np.maximum(0,1-((x-(a+b)/2)/((b-a)/2))**2)**3*np.maximum(0,1-((v-(c+d)/2)/((d-c)/2))**2)**3
                return z
            x=np.linspace(-2.3,2.3,111);v=np.linspace(.05,.95,71);xx,vv=np.meshgrid(x,v,indexing='ij');points=np.c_[xx.ravel()*scale+shift[0],(vv.ravel()*8-4)*scale+shift[1],truth(xx,vv).ravel()*scale+shift[2]];specs=[{'bounds':[a*scale+shift[0],b*scale+shift[0],c,d],'spacing':[.25*scale,.055]} for a,b,c,d in boxes]
            charts,report=fit_overlap_charts(surface,points,specs,.02*scale,.01);duplicate,duplicate_report=fit_overlap_charts(surface,points,specs+[specs[0]],.02*scale,.01);self.assertGreater(duplicate_report['duplicate_basis_columns_removed'],report['duplicate_basis_columns_removed']);self.assertEqual(duplicate_report['coefficient_count'],report['coefficient_count']);
            for a,b in zip(charts,duplicate):np.testing.assert_allclose(a['delta'],b['delta'],atol=1e-10)
            self.assertLess(report['covered_linearized_normal_max_mm'],.021*scale);parts=atlas_parts(surface,charts)
            from recovery.fair_overlap_charts import AtlasSupport
            from recovery.semantic_rims import solid_from_strips
            bottom_p=p.copy();bottom_p[:,:,2]-=scale;bottom=_occ(bottom_p,np.r_[[us[0]]*4,[us[-1]]*4],np.r_[[0.]*4,[1.]*4]);rims=[]
            for y in [ys[0],ys[-1]]:
                rp=np.array([[[x,y,z] for z in np.linspace(shift[2],shift[2]-scale,4)] for x in us]);rims.append(_occ(rp,np.r_[[us[0]]*4,[us[-1]]*4],np.r_[[0.]*4,[1.]*4]))
            _,checks=solid_from_strips([AtlasSupport(surface,parts),bottom]+rims);self.assertTrue(checks['closed_solid']);self.assertEqual(checks['solids'],1)
            def find(u,v):return next(s for s in parts if s.Bounds()[0]-1e-9<=u<=s.Bounds()[1]+1e-9 and s.Bounds()[2]-1e-9<=v<=s.Bounds()[3]+1e-9)
            for x,v in zip(np.linspace(-2.2,2.2,103),np.random.default_rng(12).uniform(.07,.93,103)):
                u=x*scale+shift[0];z=find(u,v).Value(float(u),float(v)).Z();self.assertLess(abs(z-shift[2]-truth(x,v)*scale),.024*scale)
            for x,v in [(-2.5,.5),(2.5,.5),(0,.02),(0,.98)]:
                u=x*scale+shift[0];p=gp_Pnt();du=gp_Vec();dv=gp_Vec();find(u,v).D1(float(u),float(v),p,du,dv);self.assertAlmostEqual(p.Z(),shift[2],places=10);self.assertAlmostEqual(du.Z(),0.,places=10);self.assertAlmostEqual(dv.Z(),0.,places=10)
            # The actual atlas subfaces share value and first derivatives.
            for i,a in enumerate(parts):
                for b in parts[i+1:]:
                    ua,ub,va,vb=a.Bounds();uc,ud,vc,vd=b.Bounds();samples=[]
                    if abs(ub-uc)<1e-8 or abs(ud-ua)<1e-8:
                        lo=max(va,vc);hi=min(vb,vd)
                        if hi>lo:samples=[(ub if abs(ub-uc)<1e-8 else ua,v) for v in np.linspace(lo,hi,5)]
                    if abs(vb-vc)<1e-8 or abs(vd-va)<1e-8:
                        lo=max(ua,uc);hi=min(ub,ud)
                        if hi>lo:samples=[(u,vb if abs(vb-vc)<1e-8 else va) for u in np.linspace(lo,hi,5)]
                    for u,v in samples:
                        p=gp_Pnt();q=gp_Pnt();pu=gp_Vec();pv=gp_Vec();qu=gp_Vec();qv=gp_Vec();a.D1(float(u),float(v),p,pu,pv);b.D1(float(u),float(v),q,qu,qv);self.assertLess(p.Distance(q),1e-8);self.assertLess(pu.Subtracted(qu).Magnitude(),1e-7);self.assertLess(pv.Subtracted(qv).Magnitude(),1e-7)
if __name__=='__main__':unittest.main()
