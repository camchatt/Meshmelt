import unittest
import numpy as np
from OCP.gp import gp_Pnt,gp_Vec
from recovery.semantic_rims import _occ
from recovery.fair_local_charts import fit_local_transition,replace_local_chart

class LocalChartTests(unittest.TestCase):
    def test_source_transition_detection_is_shift_and_scale_invariant(self):
        import trimesh
        from recovery.fair_local_charts import detect_transition_regions
        records=[]
        for scale,shift in [(1.,np.zeros(3)),(.7,np.array([43.,-8.,5.]))]:
            us=np.linspace(-3,3,4)*scale+shift[0];vs=np.linspace(-4,4,4)*scale+shift[1];poles=np.array([[[x,y,shift[2]] for y in vs] for x in us]);surface=_occ(poles,np.r_[[us[0]]*4,[us[-1]]*4],np.r_[[0.]*4,[1.]*4]);x=np.linspace(-2,2,161);y=np.linspace(-3,3,49);xx,yy=np.meshgrid(x,y,indexing='ij');zz=-.3*np.exp(-(xx/.12)**2)*np.cos(np.pi*yy/6)**4;vertices=np.c_[xx.ravel(),yy.ravel(),zz.ravel()]*scale+shift;faces=[]
            for i in range(len(x)-1):
                for j in range(len(y)-1):
                    a=i*len(y)+j;b=a+len(y);faces.extend([[a,b,b+1],[a,b+1,a+1]])
            mesh=trimesh.Trimesh(vertices,faces,process=False);regions=detect_transition_regions(mesh,surface,.06*scale);self.assertGreater(len(regions),0);bounds=np.array([r['bounds_mm'] for r in regions]);records.append((bounds-shift)/scale)
        np.testing.assert_allclose(records[0],records[1],atol=1e-8)

    def test_shifted_scaled_local_transition_preserves_shared_boundary_jets(self):
        for scale,shift in [(1.,np.zeros(3)),(.7,np.array([43.,-8.,5.]))]:
            us=np.linspace(-3,3,4)*scale+shift[0];vs=np.linspace(-4,4,4)*scale+shift[1];poles=np.array([[[x,y,shift[2]] for y in vs] for x in us]);surface=_occ(poles,np.r_[[us[0]]*4,[us[-1]]*4],np.r_[[0.]*4,[1.]*4]);x=np.linspace(-2,2,121);v=np.linspace(.1,.9,65);xx,vv=np.meshgrid(x,v,indexing='ij');z=-.3*np.exp(-(xx/.35)**2)*np.sin(np.pi*(vv-.1)/.8)**4;points=np.c_[xx.ravel()*scale+shift[0],(vv.ravel()*8-4)*scale+shift[1],z.ravel()*scale+shift[2]];bounds=[shift[0]-2*scale,shift[0]+2*scale,.1,.9];patch,report=fit_local_transition(surface,points,bounds,(.15*scale,.08),.025*scale,.01)
            self.assertLess(report['maximum_height_residual_mm'],.026*scale)
            self.assertLess(patch.Value(float(shift[0]),.5).Z()-shift[2],-.27*scale)
            for u,vv in [(u,v) for u in np.linspace(bounds[0],bounds[1],17) for v in [.1,.9]]+[(u,v) for u in bounds[:2] for v in np.linspace(.1,.9,17)]:
                a=gp_Pnt();b=gp_Pnt();au=gp_Vec();av=gp_Vec();bu=gp_Vec();bv=gp_Vec();surface.D1(float(u),float(vv),a,au,av);patch.D1(float(u),float(vv),b,bu,bv);self.assertLess(a.Distance(b),1e-8);self.assertLess(au.Subtracted(bu).Magnitude(),1e-7);self.assertLess(av.Subtracted(bv).Magnitude(),1e-7)
            pieces=replace_local_chart(surface,patch);self.assertEqual(len(pieces),5)
            self.assertLess(pieces[0].Value(float(us[0]+.2*scale),.5).Distance(surface.Value(float(us[0]+.2*scale),.5)),1e-10)
if __name__=='__main__':unittest.main()
