import unittest
import numpy as np
import cadquery as cq
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.BRepCheck import BRepCheck_Analyzer,BRepCheck_Shell,BRepCheck_NoError
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.gp import gp_Pnt
from recovery.radial_stitch import curved_triangle,stitch


class RadialStitchTests(unittest.TestCase):
    def test_exact_curved_triangle_preserves_all_three_boundary_curves(self):
        points=np.array([[0.,0,0],[2.,0,0],[0.,2,0]])
        base=cq.Edge.makeSpline([cq.Vector(0,0,0),cq.Vector(1,0,.1),cq.Vector(2,0,0)]).wrapped
        edges=[base,BRepBuilderAPI_MakeEdge(gp_Pnt(*points[1]),gp_Pnt(*points[2])).Edge(),
            BRepBuilderAPI_MakeEdge(gp_Pnt(*points[2]),gp_Pnt(*points[0])).Edge()]
        face=curved_triangle(edges,points)
        self.assertTrue(BRepCheck_Analyzer(face,True,False,True).IsValid())
        self.assertGreater(cq.Face(face).Area(),2.)
        for edge in edges:
            for u in np.linspace(0,1,11):
                point=cq.Edge(edge).positionAt(float(u))
                distance=BRepExtrema_DistShapeShape(cq.Vertex.makeVertex(*point.toTuple()).wrapped,face)
                self.assertTrue(distance.IsDone());self.assertLess(distance.Value(),1e-7)

    @staticmethod
    def fixture(base_z=-.01):
        source=np.array([[0.,0,0],[1.,0,0],[0.,1,0],[0.,0,1]])
        triangles=np.array([[0,2,1],[0,1,3],[1,2,3],[2,0,3]])
        candidate=source.copy();candidate[:3,2]=base_z
        order=(0,2,1);edges=[]
        for a,b in zip(order,order[1:]+order[:1]):
            edges.append((BRepBuilderAPI_MakeEdge(gp_Pnt(*candidate[a]),gp_Pnt(*candidate[b])).Edge(),a,b))
        wire=cq.Wire.assembleEdges([cq.Edge(edge) for edge,_,_ in edges])
        patch=cq.Face.makeFromWires(wire).wrapped
        return source,triangles,patch,edges

    def test_closed_parametric_band_does_not_mutate_source(self):
        source,triangles,patch,boundary=self.fixture();before=source.copy()
        solid,report=stitch([patch],boundary,source,triangles,np.array([True,False,False,False]),.1)
        np.testing.assert_array_equal(source,before)
        self.assertTrue(solid.isValid());self.assertEqual(BRepCheck_Shell(solid.Shells()[0].wrapped).Closed(),BRepCheck_NoError)
        self.assertAlmostEqual(solid.Volume(),1.01/6,places=9)
        self.assertEqual(report['boundary_transition_faces'],3)
        self.assertEqual(report['candidate_boundary_vertices_moved'],3)
        self.assertAlmostEqual(report['max_boundary_motion_mm'],.01)

    def test_excessive_motion_is_rejected_without_source_mutation(self):
        source,triangles,patch,boundary=self.fixture();before=source.copy()
        with self.assertRaisesRegex(ValueError,'motion exceeds'):
            stitch([patch],boundary,source,triangles,np.array([True,False,False,False]),.001)
        np.testing.assert_array_equal(source,before)

    def test_flipped_feature_triangles_are_rejected(self):
        source,triangles,patch,boundary=self.fixture(2.)
        with self.assertRaisesRegex(ValueError,'flip or collapse'):
            stitch([patch],boundary,source,triangles,np.array([True,False,False,False]),3.)


if __name__=='__main__':unittest.main()
