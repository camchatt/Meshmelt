import unittest
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
from OCP.gp import gp_Pnt
from OCP.BRep import BRep_Builder
from OCP.TopoDS import TopoDS_Compound
from recovery.editability import _ExactFaceDistanceIndex

class ExactFaceDistanceTests(unittest.TestCase):
    def test_identical_surface_and_real_separation(self):
        shape=BRepPrimAPI_MakeBox(1.,1.,1.).Shape();index=_ExactFaceDistanceIndex(shape)
        for xyz,expected in [((0,.4,.4),0.),((0,.6,.6),0.),((-.001,.4,.4),.001)]:
            point=BRepBuilderAPI_MakeVertex(gp_Pnt(*xyz)).Vertex()
            self.assertAlmostEqual(index.distance(point,xyz),expected,places=9)

    def test_centroid_candidates_can_miss_but_full_fallback_finds_surface(self):
        builder=BRep_Builder();compound=TopoDS_Compound();builder.MakeCompound(compound)
        builder.Add(compound,BRepPrimAPI_MakeBox(gp_Pnt(-1000,0,0),2000.,1.,.01).Shape())
        for i in range(9):builder.Add(compound,BRepPrimAPI_MakeBox(gp_Pnt(999.89,.49,.03+i*.02),.02,.02,.01).Shape())
        index=_ExactFaceDistanceIndex(compound);xyz=(999.9,.5,.01)
        point=BRepBuilderAPI_MakeVertex(gp_Pnt(*xyz)).Vertex()
        self.assertLess(index.distance(point,xyz),1e-9)
        self.assertEqual(index.fallback_queries,1)

if __name__=='__main__':unittest.main()
