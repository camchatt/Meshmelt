import unittest
from OCP.BRep import BRep_Builder
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace,BRepBuilderAPI_MakePolygon,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeEdge
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder,BRepPrimAPI_MakeBox
from OCP.Geom import Geom_BSplineSurface
from OCP.TColgp import TColgp_Array2OfPnt
from OCP.TColStd import TColStd_Array1OfReal,TColStd_Array1OfInteger
from OCP.TopoDS import TopoDS_Compound,TopoDS
from OCP.gp import gp_Pnt,gp_Pln,gp_Dir,gp_Circ,gp_Ax2
from recovery.cad_contacts import check_surface_contacts


def compound(*shapes):
    builder=BRep_Builder();result=TopoDS_Compound();builder.MakeCompound(result)
    for shape in shapes:builder.Add(result,shape)
    return result


def polygon(points):
    maker=BRepBuilderAPI_MakePolygon()
    for p in points:maker.Add(gp_Pnt(*p))
    maker.Close();return maker.Wire()


def folded_surface():
    points=TColgp_Array2OfPnt(1,2,1,4)
    profile=[(-1,-1),(1,1),(-1,1),(1,-1)]
    for i,x in enumerate([-2,2],1):
        for j,(y,z) in enumerate(profile,1):points.SetValue(i,j,gp_Pnt(x,y,z))
    uk=TColStd_Array1OfReal(1,2);um=TColStd_Array1OfInteger(1,2)
    for i,value in enumerate([0.,1.],1):uk.SetValue(i,value);um.SetValue(i,2)
    vk=TColStd_Array1OfReal(1,4);vm=TColStd_Array1OfInteger(1,4)
    for i,value in enumerate([0.,1.,2.,3.],1):vk.SetValue(i,value);vm.SetValue(i,2 if i in (1,4) else 1)
    surface=Geom_BSplineSurface(points,uk,vk,um,vm,1,1)
    return BRepBuilderAPI_MakeFace(surface,1e-7).Face()


class CADContactTests(unittest.TestCase):
    def test_distinct_parameters_on_one_folded_surface_are_confirmed(self):
        report=check_surface_contacts(folded_surface())
        self.assertEqual(report['status'],'confirmed_contact',report);contact=report['confirmed_contacts'][0]
        self.assertEqual(contact['face_indices'],[0,0]);self.assertLess(contact['surface_gap_mm'],1e-6)
        self.assertGreater(contact['normal_crossing_angle_deg'],20);self.assertGreater(contact['normalized_uv_separation'],.1)
        self.assertTrue(contact['both_inside_trim'])

    def test_crossing_different_planes_are_confirmed(self):
        a=BRepBuilderAPI_MakeFace(polygon([[-2,-2,0],[2,-2,0],[2,2,0],[-2,2,0]])).Face()
        b=BRepBuilderAPI_MakeFace(polygon([[.13,-1,-1],[.13,1,-1],[.13,1,1],[.13,-1,1]])).Face()
        report=check_surface_contacts(compound(a,b));self.assertEqual(report['status'],'confirmed_contact',report)

    def test_overlapping_coplanar_faces_are_contacts(self):
        a=BRepBuilderAPI_MakeFace(polygon([[-2,-2,0],[2,-2,0],[2,2,0],[-2,2,0]])).Face()
        b=BRepBuilderAPI_MakeFace(polygon([[-1,-1,0],[3,-1,0],[3,3,0],[-1,3,0]])).Face()
        report=check_surface_contacts(compound(a,b));self.assertEqual(report['status'],'confirmed_contact',report)
        self.assertEqual(report['confirmed_contacts'][0]['kind'],'coincident_or_tangential_contact')

    def test_valid_cylinder_shared_edges_and_periodic_seam_pass(self):
        report=check_surface_contacts(BRepPrimAPI_MakeCylinder(2.,5.).Shape())
        self.assertTrue(report['passed'],report);self.assertTrue(report['complete'])

    def test_intersection_only_inside_trimmed_hole_is_not_confirmed(self):
        outer=polygon([[-3,-3,0],[3,-3,0],[3,3,0],[-3,3,0]])
        hole=BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(0,0,0),gp_Dir(0,0,1)),1.5)).Edge()).Wire()
        maker=BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0,0,0),gp_Dir(0,0,1)),outer);maker.Add(TopoDS.Wire_s(hole.Reversed()))
        blade=BRepBuilderAPI_MakeFace(polygon([[.13,-.5,-1],[.13,.5,-1],[.13,.5,1],[.13,-.5,1]])).Face()
        report=check_surface_contacts(compound(maker.Face(),blade));self.assertTrue(report['passed'],report)

    def test_resource_exhaustion_is_inconclusive_not_clean(self):
        shape=BRepPrimAPI_MakeBox(1.,2.,3.).Shape()
        for options in ({'max_triangles':2},{'time_limit':0.}):
            report=check_surface_contacts(shape,**options);self.assertEqual(report['status'],'inconclusive');self.assertFalse(report['passed']);self.assertFalse(report['complete'])


if __name__=='__main__':unittest.main()
