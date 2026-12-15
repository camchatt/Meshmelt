"""Merged connector sections still carry recoverable outer-rim evidence."""
import unittest
import numpy as np
import trimesh
from recovery.semantic_rims import refine_upper_sections
from recovery.occ_tools import tessellate

class FairCoverageTests(unittest.TestCase):
    def test_connector_interval_outer_feature_is_not_skipped(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox,BRepPrimAPI_MakeCylinder
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
        from OCP.gp import gp_Pnt,gp_Dir,gp_Ax2
        def box(origin,extent):return BRepPrimAPI_MakeBox(gp_Pnt(*map(float,origin)),*map(float,extent)).Shape()
        upper=box([5,2,3],[30,8,2]);lip=box([19,9.5,3],[2,1.5,1]);post=BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(20,6,.5),gp_Dir(0,0,1)),1.,3.).Shape();shape=upper
        for part in [lip,post,box([0,0,0],[40,12,1])]:shape=BRepAlgoAPI_Fuse(shape,part).Shape()
        v,f,_=tessellate(shape,.03,.1);mesh=trimesh.Trimesh(v,f,process=True);before=mesh.vertices.copy();xs=np.array([5.1,10,15,25,30,34.9]);upper_profiles=[];lower_profiles=[]
        for x in xs:
            ps=sorted(mesh.section([1,0,0],[float(x),0,0]).discrete,key=lambda p:p[:,2].mean());lower_profiles.append(ps[0]);upper_profiles.append(ps[1])
        dense,profiles=refine_upper_sections(mesh,xs,upper_profiles,lower_profiles);i=int(np.argmin(abs(dense-20)))
        self.assertLess(abs(dense[i]-20),.15);self.assertAlmostEqual(profiles[i][:,1].max(),11.,places=6);self.assertGreaterEqual(profiles[i][:,2].min(),2.)
        np.testing.assert_array_equal(mesh.vertices,before)

if __name__=='__main__':unittest.main()
