import math,unittest
from types import SimpleNamespace
import numpy as np
from mesh2cad.brep import Builder
from mesh2cad.fit import Cylinder
from OCP.Geom import Geom_CylindricalSurface
from OCP.gp import gp_Ax3,gp_Pnt,gp_Dir
from OCP.BRepCheck import BRepCheck_Analyzer

class PeriodicBoundaryTests(unittest.TestCase):
    def band(self,angles):
        n=len(angles);xy=np.c_[10*np.cos(angles),10*np.sin(angles)]
        vertices=np.r_[np.c_[xy,np.zeros(n)],np.c_[xy,np.full(n,4.)]]
        faces=[]
        for i in range(n):
            j=(i+1)%n;faces.extend([[i,j,j+n],[i,j+n,i+n]])
        builder=object.__new__(Builder);builder.V=vertices;builder.F=np.asarray(faces);builder.ctol=1e-6;builder.report={}
        builder.chains={0:{'verts':list(range(n))+[0],'closed':True},1:{'verts':list(range(n,2*n))+[n],'closed':True}}
        builder.loops={0:[[(0,True)],[(1,False)]]}
        region=SimpleNamespace(kind='cylinder',prim=Cylinder([0,0,0],[0,0,1],10),tris=np.arange(len(faces)))
        builder.regions=[region];return builder,region

    def test_nonuniform_full_ring_uses_winding_instead_of_spacing(self):
        angles=np.r_[np.linspace(0,.1,40,endpoint=False),np.linspace(.2,2*math.pi-.2,20)]
        builder,region=self.band(angles)
        self.assertFalse(builder._arc_range(angles)[2])
        self.assertTrue(builder._boundary_winds_axis(0,np.zeros(3),np.array([0.,0,1])))
        surface=Geom_CylindricalSurface(gp_Ax3(gp_Pnt(0,0,0),gp_Dir(0,0,1)),10.)
        frame=builder._frame(np.zeros(3),np.array([0.,0,1]),np.array([1.,0,0]))
        face=builder._rect_face(0,region,surface,frame)
        self.assertIsNotNone(face);self.assertTrue(BRepCheck_Analyzer(face,True,False,True).IsValid())
        self.assertAlmostEqual(builder._face_area(face),2*math.pi*10*4,places=8)

    def test_partial_patch_boundary_does_not_claim_full_ring(self):
        builder,region=self.band(np.linspace(0,1.,12))
        n=12;builder.chains={0:{'verts':list(range(n))+list(range(2*n-1,n-1,-1))+[0],'closed':True}}
        builder.loops={0:[[(0,True)]]}
        self.assertFalse(builder._boundary_winds_axis(0,np.zeros(3),np.array([0.,0,1])))

    def test_no_boundary_or_axis_pole_does_not_establish_winding(self):
        builder,region=self.band(np.linspace(0,2*math.pi,16,endpoint=False))
        builder.loops={};self.assertFalse(builder._boundary_winds_axis(0,np.zeros(3),np.array([0.,0,1])))
        builder.loops={0:[[(0,True)]]};builder.V[0]=[0,0,0]
        self.assertFalse(builder._boundary_winds_axis(0,np.zeros(3),np.array([0.,0,1])))

if __name__=='__main__':unittest.main()
