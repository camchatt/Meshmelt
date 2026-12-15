import unittest,numpy as np,trimesh
from OCP.Geom import Geom_CylindricalSurface
from OCP.gp import gp_Ax3,gp_Pnt,gp_Dir,gp_Pnt2d
from OCP.GCE2d import GCE2d_MakeSegment
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeFace
from OCP.BRep import BRep_Builder,BRep_Tool
from OCP.BRepLib import BRepLib
from OCP.TopoDS import TopoDS_Face,TopoDS_Vertex
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopLoc import TopLoc_Location
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.TopTools import TopTools_IndexedMapOfShape
from OCP.TopExp import TopExp
from OCP.TopAbs import TopAbs_VERTEX,TopAbs_EDGE
from recovery.cad_topology import face_boundary_components

class CadTopologyTests(unittest.TestCase):
    def face(self,holes):
        surface=Geom_CylindricalSurface(gp_Ax3(gp_Pnt(),gp_Dir(0,0,1)),2)
        builder=BRep_Builder();face=TopoDS_Face();builder.MakeFace(face,surface,1e-7);vertices={}
        def vertex(uv):
            if uv not in vertices:
                v=TopoDS_Vertex();builder.MakeVertex(v,surface.Value(*uv),1e-7);vertices[uv]=v
            return vertices[uv]
        for index,coords in enumerate([[(0,0),(2,0),(2,4),(0,4)]]+holes):
            area=sum(coords[i][0]*coords[(i+1)%len(coords)][1]-coords[(i+1)%len(coords)][0]*coords[i][1] for i in range(len(coords)))
            if index and area>0:coords=coords[::-1]
            wire=BRepBuilderAPI_MakeWire()
            for i,p in enumerate(coords):
                q=coords[(i+1)%len(coords)];curve=GCE2d_MakeSegment(gp_Pnt2d(*p),gp_Pnt2d(*q)).Value()
                edge=BRepBuilderAPI_MakeEdge(curve,surface,vertex(p),vertex(q)).Edge();BRepLib.BuildCurve3d_s(edge,1e-9);wire.Add(edge)
            builder.Add(face,wire.Wire())
        return face

    def check_euler(self,face,expected):
        self.assertTrue(BRepCheck_Analyzer(face).IsValid())
        counts=[]
        for kind in (TopAbs_VERTEX,TopAbs_EDGE):
            m=TopTools_IndexedMapOfShape();TopExp.MapShapes_s(face,kind,m);counts.append(m.Extent())
        wires,components=face_boundary_components(face)
        euler=counts[0]-counts[1]+1-max(0,components-1)
        self.assertEqual(euler,expected)
        BRepMesh_IncrementalMesh(face,.001,False,.1,False);tri=BRep_Tool.Triangulation_s(face,TopLoc_Location())
        self.assertIsNotNone(tri)
        points=np.array([[tri.Node(i).X(),tri.Node(i).Y(),tri.Node(i).Z()] for i in range(1,tri.NbNodes()+1)])
        triangles=np.array([tri.Triangle(i).Get() for i in range(1,tri.NbTriangles()+1)])-1
        self.assertEqual(trimesh.Trimesh(points,triangles,process=False).euler_number,expected)

    def test_simple_cylinder_patch(self):self.check_euler(self.face([]),1)
    def test_cylinder_hole_touching_outer_boundary_uses_shared_vertex(self):
        face=self.face([[(0,0),(.5,2),(1,1)]])
        self.assertEqual(face_boundary_components(face),(2,1));self.check_euler(face,0)
    def test_cylinder_two_holes_one_touching_outer_boundary(self):
        face=self.face([[(0,0),(.5,2),(1,1)],[(1.4,2),(1.4,3),(1.8,2.5)]])
        self.assertEqual(face_boundary_components(face),(3,2));self.check_euler(face,-1)
    def test_disconnected_hole_remains_a_hole(self):
        face=self.face([[(.3,.7),(.5,1.5),(.9,.7)]])
        self.assertEqual(face_boundary_components(face),(2,2));self.check_euler(face,0)

if __name__=='__main__':unittest.main()
