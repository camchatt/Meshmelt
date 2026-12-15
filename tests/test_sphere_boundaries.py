import unittest,tempfile,json,math
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from mesh2cad.brep import Builder
from mesh2cad.fit import Sphere,Cylinder,_couple_sphere_boundaries
from mesh2cad.segment import Region
from recovery.convert import _convert_primary
from recovery.editability import exercise_step
from OCP.Geom import Geom_SphericalSurface
from OCP.gp import gp_Ax3,gp_Pnt,gp_Dir
from OCP.BRepCheck import BRepCheck_Analyzer

class SphereBoundaryTests(unittest.TestCase):
    def cap(self,hole):
        radius=12.;n=32;angles=np.linspace(0,2*math.pi,n,endpoint=False)
        ring=np.c_[radius*np.cos(angles),radius*np.sin(angles),np.zeros(n)]
        if hole:
            upper=np.c_[2*np.cos(angles),2*np.sin(angles),np.full(n,math.sqrt(radius**2-4))]
            vertices=np.r_[ring,upper];faces=[]
            for i in range(n):
                j=(i+1)%n;faces.extend([[i,j,j+n],[i,j+n,i+n]])
            chains=[{'verts':list(range(n))+[0],'closed':True},{'verts':list(range(n,2*n))+[n],'closed':True}]
            loops=[[(0,True)],[(1,False)]]
        else:
            # The closed outer latitude bounds a cap even without a pole sample.
            vertices=np.r_[ring,[[radius*math.cos(1.45),0,radius*math.sin(1.45)]]]
            faces=[[i,(i+1)%n,n] for i in range(n)]
            chains=[{'verts':list(range(n))+[0],'closed':True}];loops=[[(0,True)]]
        builder=object.__new__(Builder);builder.V=vertices;builder.F=np.asarray(faces);builder.ctol=1e-6;builder.report={}
        builder.chains=chains;builder.loops={0:loops}
        region=SimpleNamespace(kind='sphere',prim=Sphere([0,0,0],radius),tris=np.arange(len(faces)))
        builder.regions=[region];frame=builder._frame(np.zeros(3),np.array([0.,0,1]),np.array([1.,0,0]))
        surface=Geom_SphericalSurface(gp_Ax3(gp_Pnt(0,0,0),gp_Dir(0,0,1),gp_Dir(1,0,0)),radius)
        return builder,region,surface,frame

    def test_near_pole_port_ring_is_not_replaced_by_a_closed_pole(self):
        builder,region,surface,frame=self.cap(True)
        face=builder._rect_face(0,region,surface,frame)
        self.assertIsNotNone(face);self.assertTrue(BRepCheck_Analyzer(face,True,False,True).IsValid())
        self.assertAlmostEqual(builder._face_area(face),2*math.pi*12*math.sqrt(140),places=6)
        self.assertTrue(builder.report['spherical_pole_boundaries'][0]['upper_boundary_preserved'])
        self.assertFalse(builder.report['spherical_pole_boundaries'][0]['upper_extended_to_pole'])

    def test_unbounded_cap_still_extends_to_its_real_pole(self):
        builder,region,surface,frame=self.cap(False)
        face=builder._rect_face(0,region,surface,frame)
        self.assertIsNotNone(face);self.assertTrue(BRepCheck_Analyzer(face,True,False,True).IsValid())
        self.assertAlmostEqual(builder._face_area(face),2*math.pi*12**2,places=6)
        self.assertTrue(builder.report['spherical_pole_boundaries'][0]['upper_extended_to_pole'])

    def test_centered_sphere_circle_is_derived_from_supports_within_budget(self):
        angles=np.linspace(0,2*math.pi,48,endpoint=False)
        points=np.c_[2*np.cos(angles),2*np.sin(angles),np.full(len(angles),math.sqrt(21)+2e-7)]
        original=points.copy()
        regions=[Region('sphere',Sphere([1e-7,0,0],5.),[0]),Region('cylinder',Cylinder([0,0,0],[0,0,1],2.),[1])]
        output,vertices,records,circles=_couple_sphere_boundaries(points,regions,[np.arange(len(points))]*2,points,1e-5)
        self.assertTrue(records[0]['accepted']);self.assertEqual(len(circles),1)
        self.assertLess(np.max(abs(output[0].prim.dist(vertices))),1e-12)
        self.assertLess(np.max(abs(output[1].prim.dist(vertices))),1e-12)
        self.assertLess(np.max(np.linalg.norm(vertices-original,axis=1)),1e-5)
        np.testing.assert_array_equal(points,original)
        np.testing.assert_array_equal(regions[0].prim.c,[1e-7,0,0])

    def test_off_axis_and_tangent_cylinders_are_declined(self):
        angles=np.linspace(0,2*math.pi,48,endpoint=False)
        for offset,radius in ((.5,2.),(0.,5.)):
            xy=np.c_[offset+radius*np.cos(angles),radius*np.sin(angles)]
            points=np.c_[xy,np.sqrt(np.maximum(0.,25.-np.sum(xy**2,axis=1)))]
            regions=[Region('sphere',Sphere([0,0,0],5.),[0]),Region('cylinder',Cylinder([offset,0,0],[0,0,1],radius),[1])]
            index=[np.arange(len(points))]*2
            output,vertices,records,circles=_couple_sphere_boundaries(points,regions,index,points,1e-5)
            self.assertFalse(records[0]['accepted']);self.assertFalse(circles)
            np.testing.assert_array_equal(vertices,points)
            np.testing.assert_array_equal(output[0].prim.c,regions[0].prim.c)

    def test_dome_both_orientations_pass_compact_conversion_and_all_four_edits(self):
        fixture=Path(__file__).parent/'fixtures'/'sphere_boundaries'
        with tempfile.TemporaryDirectory() as directory:
            for variant in ('fine','3axis'):
                source=fixture/variant;out=Path(directory)/variant;out.mkdir()
                quality=_convert_primary(source/'input.stl',out/'candidate.step',policy='analytic',samples=500)
                self.assertTrue(quality['acceptance']['accepted'])
                self.assertEqual(quality['step_quality']['surface_type_counts'],{'sphere':1,'cylinder':5,'plane':6})
                construction=json.loads((out/'candidate.construction.json').read_text())
                self.assertEqual(construction['faces_fallback'],0)
                coupling=construction['coupled_supports'];self.assertTrue(coupling['sphere_boundary_constraints'][0]['accepted'])
                self.assertLessEqual(coupling['max_construction_vertex_displacement_mm'],coupling['fit_budget_mm'])
                edits=exercise_step(out/'candidate.step',out/'edits',source/'reference.step')
                for edit in edits['operations']:self.assertTrue(edit['passed'],edit)

if __name__=='__main__':unittest.main()
