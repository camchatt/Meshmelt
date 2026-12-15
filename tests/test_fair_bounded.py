import unittest
import numpy as np
from scipy import sparse
from recovery.fair_regions import bounded_fair_solve

class BoundedFairSolveTests(unittest.TestCase):
    def test_bounded_fair_fit_retains_transition_and_reduces_noise(self):
        n=81;x=np.linspace(-2,2,n);truth=.3*np.tanh(2*x);values=truth+.015*np.sin(np.arange(n)*2.3)
        difference=sparse.diags([np.ones(n-2),-2*np.ones(n-2),np.ones(n-2)],[0,1,2],shape=(n-2,n),format='csr')
        c,report=bounded_fair_solve(sparse.eye(n,format='csr'),values,(difference.T@difference)*10.,.025)
        self.assertLessEqual(np.max(abs(c-values)),.0251)
        self.assertLess(np.linalg.norm(difference@c),np.linalg.norm(difference@values))
        self.assertGreater(c[-1]-c[0],.5)
    def test_exact_derivative_gram_penalizes_midpoint_blind_mode(self):
        from recovery.fair_regions import derivative_gram,_basis
        knots=np.array([0.,0.,0.,0.,1.,1.,1.,1.])
        # The cubic 1 - 6x + 12x^2 - 8x^3 vanishes at the midpoint.
        coefficients=np.array([1.,-1.,1.,-1.])
        midpoint=_basis([.5],knots,3)@coefficients
        self.assertAlmostEqual(float(midpoint[0]),0.,places=12)
        energy=float(coefficients@derivative_gram(knots,3,0)@coefficients)
        self.assertAlmostEqual(energy,1/7,places=12)
        # Derivative energy scales under translated/scaled physical domains.
        scaled=7.+3.*knots
        original=float(coefficients@derivative_gram(knots,3,2)@coefficients)
        changed=float(coefficients@derivative_gram(scaled,3,2)@coefficients)
        self.assertAlmostEqual(changed,original/27,places=10)

    def test_coefficient_halfspace_is_enforced_during_fit(self):
        design=sparse.csr_matrix([[1.,0.],[.5,.5],[0.,1.]])
        values=np.array([-.04,.05,.13])
        c,report=bounded_fair_solve(design,values,sparse.eye(2)*.001,.06,coefficient_lower=0.)
        self.assertGreaterEqual(float(c.min()),-1e-4)
        self.assertLessEqual(float(np.max(abs(design@c-values))),.0601)
        impossible,failed=bounded_fair_solve(sparse.eye(1),np.array([0.]),sparse.eye(1),.1,iterations=100,coefficient_lower=1.)
        self.assertFalse(failed['converged'])
        self.assertGreater(failed['primal_residual_mm'],.1)

    def test_clustered_arc_knots_have_no_unsampled_excursion(self):
        from recovery.fair_regions import _basis,derivative_gram
        knots=np.r_[[0.]*4,[.1,.2,.3,.4],np.linspace(.45,.55,21),[.6,.7,.8,.9],[1.]*4]
        coarse=_basis(np.linspace(0,1,33),knots,3).toarray()
        self.assertLess(np.linalg.matrix_rank(coarse),coarse.shape[1])
        x=np.linspace(0,1,257);design=_basis(x,knots,3);values=.02*np.sin(2*np.pi*x)
        self.assertEqual(np.linalg.matrix_rank(design.toarray()),design.shape[1])
        coeff,report=bounded_fair_solve(design,values,derivative_gram(knots,3,2)*1e-6,.001)
        dense=np.linspace(0,1,2049);error=_basis(dense,knots,3)@coeff-.02*np.sin(2*np.pi*dense)
        self.assertLess(float(np.max(abs(error))),.0012)

    def test_infeasible_envelope_is_reported_not_certified(self):
        c,report=bounded_fair_solve(sparse.csr_matrix([[1.],[1.]]),np.array([0.,1.]),sparse.eye(1),.1,iterations=100)
        self.assertFalse(report['converged'])
        self.assertGreater(report['maximum_sample_residual_mm'],.1)
    def test_round_feature_minimax_improves_peak_without_reference_geometry(self):
        from recovery.layered_sections import _circle
        angle=np.linspace(0,2*np.pi,64,endpoint=False)
        radius=3.+.08*np.cos(3*angle)+.025*np.sin(5*angle)
        points=np.c_[radius*np.cos(angle),radius*np.sin(angle)]
        for scale,shift in [(1.,np.array([0.,0.])),(.7,np.array([43.,-8.]))]:
            center,r,report=_circle(points*scale+shift,.05*scale)
            self.assertTrue(report['minimax_refinement_used'])
            self.assertLessEqual(report['max_radial_residual_mm'],report['initial_least_squares_max_mm']+1e-9)
            self.assertLess(np.linalg.norm(center-shift),.1*scale)
            self.assertLess(abs(r-3*scale),.1*scale)

    def test_bore_wall_constraints_do_not_depress_precut_caps(self):
        import trimesh
        from test_fair_semantic_rims import SemanticRimTests
        from recovery.semantic_rims import fit_strips,solid_from_strips
        from recovery.occ_tools import tessellate,solid_checks
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.gp import gp_Ax2,gp_Pnt,gp_Dir
        x,profiles,top,bottom=SemanticRimTests().fixture()
        supports,_=fit_strips(x,profiles,top,bottom)
        body,_=solid_from_strips(supports)
        tool=BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(20,0,-2),gp_Dir(0,0,1)),1.,1.8,4.).Shape()
        source=BRepAlgoAPI_Cut(body,tool).Shape();v,f,_=tessellate(source,.04,.2)
        mesh=trimesh.Trimesh(v,f,process=True)
        rebuilt,report=fit_strips(x,profiles,top,bottom,False,.06,(),mesh,False,None,[[[18,-2],[22,2]]])
        for xx,yy in [(20,0),(17,0),(23,0)]:
            edge0=rebuilt[0].Value(xx,0).Y();edge1=rebuilt[0].Value(xx,1).Y();vv=(yy-edge0)/(edge1-edge0)
            self.assertLess(abs(rebuilt[0].Value(xx,vv).Z()-top.Value(xx,yy).Z()),.065)
        rebuilt_body,_=solid_from_strips(rebuilt);cut=BRepAlgoAPI_Cut(rebuilt_body,tool).Shape()
        checks=solid_checks(cut);self.assertTrue(checks['closed_solid']);self.assertEqual(checks['solids'],1)
        self.assertLess(checks['volume'],solid_checks(rebuilt_body)['volume'])

    def test_nonfinite_and_invalid_bound_rejected(self):
        for values,bound in [(np.array([np.nan]),.1),(np.array([0.]),0),(np.array([0.]),np.inf)]:
            with self.assertRaises(ValueError):bounded_fair_solve(sparse.eye(1),values,sparse.eye(1),bound)

if __name__=='__main__':unittest.main()
