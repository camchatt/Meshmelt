"""Procedural periodic trims must survive STEP without reader healing."""
import tempfile,unittest,math
from pathlib import Path
import numpy as np
from OCP.BRep import BRep_Builder,BRep_Tool
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeVertex,BRepBuilderAPI_MakeWire
from OCP.BRepLib import BRepLib
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.Geom import Geom_CylindricalSurface,Geom_ConicalSurface
from OCP.Geom2d import Geom2d_Line
from OCP.gp import gp_Ax3,gp_Pnt,gp_Dir,gp_Pnt2d,gp_Dir2d
from OCP.TopoDS import TopoDS,TopoDS_Face
from OCP.STEPControl import STEPControl_Reader
from OCP.StepToTopoDS import StepToTopoDS_Builder,StepToTopoDS_NMTool
from OCP.StepShape import StepShape_ShellBasedSurfaceModel
from OCP.StepData import StepData_Factors
from recovery.portable_trims import finite_periodic_trims
from recovery.occ_tools import faces_of
from mesh2cad.brep import write_step


def skew_band(cone=False,rotated=False):
    axis=gp_Ax3(gp_Pnt(17.,-23.,31.) if rotated else gp_Pnt(),gp_Dir(1.,2.,3.) if rotated else gp_Dir(0.,0.,1.))
    surface=Geom_ConicalSurface(axis,.3,8.) if cone else Geom_CylindricalSurface(axis,8.)
    start=2.71;top=start+.021;period=2*math.pi;vertices=[]
    for u,v in ((start,0.),(top,5.)):
        vertices.append(BRepBuilderAPI_MakeVertex(surface.Value(u,v)).Vertex())
    face=TopoDS_Face();builder=BRep_Builder();builder.MakeFace(face,surface,1e-8)
    rings=[]
    for u,v,vertex in ((start,0.,vertices[0]),(top,5.,vertices[1])):
        points=[vertex]+[BRepBuilderAPI_MakeVertex(surface.Value(u+j*period/8,v)).Vertex() for j in range(1,8)]+[vertex]
        edges=[]
        for j in range(8):
            line=Geom2d_Line(gp_Pnt2d(u+j*period/8,v),gp_Dir2d(1.,0.))
            edge=BRepBuilderAPI_MakeEdge(line,surface,points[j],points[j+1],0.,period/8).Edge()
            BRepLib.BuildCurve3d_s(edge,1e-8);edges.append(edge)
        rings.append(edges)
    delta=np.array([top-start,5.]);length=float(np.linalg.norm(delta));low=Geom2d_Line(gp_Pnt2d(start,0.),gp_Dir2d(*delta));high=Geom2d_Line(gp_Pnt2d(start+period,0.),gp_Dir2d(*delta))
    seam=BRepBuilderAPI_MakeEdge(high,surface,vertices[0],vertices[1],0.,length).Edge();builder.UpdateEdge(seam,high,low,face,1e-7);builder.Range(seam,face,0.,length)
    BRepLib.BuildCurve3d_s(seam,1e-8)
    wire=BRepBuilderAPI_MakeWire()
    for edge in rings[0]:wire.Add(edge)
    wire.Add(seam)
    for edge in reversed(rings[1]):wire.Add(TopoDS.Edge_s(edge.Reversed()))
    wire.Add(TopoDS.Edge_s(seam.Reversed()));builder.Add(face,wire.Wire())
    return face


def raw_surface(path):
    reader=STEPControl_Reader();assert int(reader.ReadFile(str(path)))==1
    reader.WS().InitTransferReader(5);model=reader.StepModel()
    for i in range(1,model.NbEntities()+1):
        entity=model.Value(i)
        if isinstance(entity,StepShape_ShellBasedSurfaceModel):
            builder=StepToTopoDS_Builder();builder.SetPrecision(1e-7);builder.SetMaxTol(1e-7)
            builder.Init(entity,reader.WS().MapReader(),StepToTopoDS_NMTool(),StepData_Factors())
            return builder.Value()
    raise AssertionError('No STEP surface model')


class PortableTrimTests(unittest.TestCase):
    def test_skew_periodic_seam_raw_roundtrip_and_rigid_frames(self):
        for cone in (False,True):
            for rotated in (False,True):
                with self.subTest(cone=cone,rotated=rotated),tempfile.TemporaryDirectory() as directory:
                    face=skew_band(cone,rotated);self.assertTrue(BRepCheck_Analyzer(face,True,False,True).IsValid())
                    shape,report=finite_periodic_trims(face);self.assertGreater(report['finite_line_pcurves'],0)
                    self.assertTrue(BRepCheck_Analyzer(face,True,False,True).IsValid())
                    # Analytic support remains exact in the original world frame.
                    original=BRep_Tool.Surface_s(face)
                    for patch in faces_of(shape):
                        surface=BRep_Tool.Surface_s(patch)
                        if hasattr(surface,'BasisSurface'):surface=surface.BasisSurface()
                        self.assertIs(type(surface),type(original))
                        for u,v in ((3.,1.),(5.,2.),(7.,4.)):
                            self.assertLess(surface.Value(u,v).Distance(original.Value(u,v)),1e-11)
                    path=Path(directory)/'roundtrip.step';self.assertTrue(write_step(shape,path,tolerance=1e-7))
                    self.assertTrue(BRepCheck_Analyzer(raw_surface(path),True,False,True).IsValid())

    def test_projected_source_chords_retain_exact_ranges_after_periodic_split(self):
        import trimesh
        from types import SimpleNamespace
        from mesh2cad.fit import Cylinder
        from recovery.conforming_surfaces import conical_ring
        angles=np.linspace(.371,.371+2*math.pi,23,endpoint=False)
        low=np.c_[8*np.cos(angles),8*np.sin(angles),np.zeros(len(angles))]
        high=np.c_[8*np.cos(angles+.017),8*np.sin(angles+.017),np.full(len(angles),5.)]
        n=len(angles);triangles=[]
        for i in range(n):
            j=(i+1)%n;triangles.extend([[i,j,j+n],[i,j+n,i+n]])
        mesh=trimesh.Trimesh(np.r_[low,high],triangles,process=False)
        region=SimpleNamespace(kind='cylinder',prim=Cylinder([0,0,0],[0,0,1],8.),tris=np.arange(len(triangles)))
        face,_,_,_=conical_ring(mesh,region)
        shape,report=finite_periodic_trims(face)
        self.assertFalse(report['tolerance_annotations_increased'])
        self.assertLessEqual(report['new_split_edge_precision']['adaptive_max_curve_pcurve_mm'],1e-8)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'projected-source.step';self.assertTrue(write_step(shape,path,tolerance=1e-7))
            self.assertTrue(BRepCheck_Analyzer(raw_surface(path),True,False,True).IsValid())

    def test_reversed_periodic_faces_preserve_seam_pair_order_and_orientation(self):
        for cone in (False,True):
            for rotated in (False,True):
                with self.subTest(cone=cone,rotated=rotated),tempfile.TemporaryDirectory() as directory:
                    face=skew_band(cone,rotated);face.Reverse()
                    original_orientation=face.Orientation()
                    shape,report=finite_periodic_trims(face)
                    self.assertEqual(face.Orientation(),original_orientation)
                    self.assertTrue(all(f.Orientation()==original_orientation for f in faces_of(shape)))
                    self.assertFalse(report['tolerance_annotations_increased'])
                    path=Path(directory)/'reversed.step';self.assertTrue(write_step(shape,path,tolerance=1e-7))
                    self.assertTrue(BRepCheck_Analyzer(raw_surface(path),True,False,True).IsValid())

    def test_three_independent_irregular_source_chord_annuli_remain_intact(self):
        import trimesh
        from types import SimpleNamespace
        from mesh2cad.fit import Cylinder
        from recovery.conforming_surfaces import conical_ring
        from OCP.TopoDS import TopoDS_Compound
        compound=TopoDS_Compound();builder=BRep_Builder();builder.MakeCompound(compound)
        for k,(radius,height,n) in enumerate(((3.2,4.1,31),(6.7,5.9,47),(11.4,8.2,67))):
            angles=np.linspace(.217*(k+1),.217*(k+1)+2*math.pi,n,endpoint=False)
            angles+=.01*np.sin(3*angles)
            upper=angles+.019*(k+1)
            low=np.c_[radius*np.cos(angles),radius*np.sin(angles),.02*np.sin(3*angles)]
            high=np.c_[radius*np.cos(upper),radius*np.sin(upper),height+.01*np.cos(5*upper)]
            triangles=[]
            for i in range(n):
                j=(i+1)%n;triangles.extend([[i,j,j+n],[i,j+n,i+n]])
            mesh=trimesh.Trimesh(np.r_[low,high],triangles,process=False)
            region=SimpleNamespace(kind='cylinder',prim=Cylinder([0,0,0],[0,0,1],radius),tris=np.arange(len(triangles)))
            face,_,_,_=conical_ring(mesh,region)
            if k%2:face.Reverse()
            builder.Add(compound,face)
        shape,report=finite_periodic_trims(compound)
        self.assertEqual(report['closed_analytic_faces_divided'],3)
        self.assertEqual(len(faces_of(shape)),6)
        self.assertTrue(BRepCheck_Analyzer(shape,True,False,True).IsValid())
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'independent-annuli.step';self.assertTrue(write_step(shape,path,tolerance=1e-7))
            self.assertTrue(BRepCheck_Analyzer(raw_surface(path),True,False,True).IsValid())

    def test_existing_looser_annotation_is_preserved_but_new_iso_edges_are_bounded(self):
        from recovery.occ_tools import edges_of
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
        from OCP.TopoDS import TopoDS_Compound
        from OCP.gp import gp_Pln
        face=skew_band();plane=BRepBuilderAPI_MakeFace(gp_Pln(),0.,1.,0.,1.).Face()
        edge=edges_of(plane)[0];builder=BRep_Builder();builder.UpdateEdge(edge,4e-7)
        compound=TopoDS_Compound();builder.MakeCompound(compound);builder.Add(compound,face);builder.Add(compound,plane)
        shape,report=finite_periodic_trims(compound)
        self.assertEqual(BRep_Tool.Tolerance_s(edge),4e-7)
        self.assertAlmostEqual(report['annotation_maxima_after']['edge_mm'],4e-7)
        self.assertGreater(report['new_split_edge_precision']['new_edges'],0)
        self.assertEqual(report['new_split_edge_precision']['existing_edge_budget_mm'],1e-7)
        self.assertLessEqual(report['new_split_edge_precision']['adaptive_max_curve_pcurve_mm'],1e-8)
        self.assertTrue(BRepCheck_Analyzer(shape,True,False,True).IsValid())
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'different-annotations.step'
            self.assertTrue(write_step(shape,path,tolerance=1e-7))
            self.assertTrue(BRepCheck_Analyzer(raw_surface(path),True,False,True).IsValid())


    def test_bounded_torus_preserves_edges_annotations_and_rigid_frame(self):
        from OCP.Geom import Geom_ToroidalSurface
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
        from recovery.occ_tools import edges_of, face_info
        from recovery.portable_trims import _bounded_periodic_tori, _annotation_snapshot, _check_surviving_annotations
        for rotated in (False, True):
            with self.subTest(rotated=rotated), tempfile.TemporaryDirectory() as directory:
                axis=gp_Ax3(gp_Pnt(37.,-19.,11.),gp_Dir(1.,2.,-3.)) if rotated else gp_Ax3()
                surface=Geom_ToroidalSurface(axis,12.3,2.4)
                face=BRepBuilderAPI_MakeFace(surface,.67,.71,-.02,.02,1e-7).Face()
                if rotated: face.Reverse()
                orientation=face.Orientation(); edges=edges_of(face)
                curves=[BRep_Tool.Curve_s(e,0.,0.) for e in edges]
                annotations=_annotation_snapshot(face); area=face_info(face)['area']
                report=_bounded_periodic_tori(face)
                self.assertEqual(len(report),1)
                self.assertEqual(report[0]['geometric_family'],'torus')
                self.assertLess(report[0]['max_curve_pcurve_mm'],1e-8)
                self.assertEqual(face.Orientation(),orientation)
                _check_surviving_annotations(face,annotations)
                self.assertTrue(all(BRep_Tool.Curve_s(e,0.,0.)==c for e,c in zip(edges,curves)))
                self.assertAlmostEqual(face_info(face)['area'],area,places=8)
                self.assertTrue(BRepCheck_Analyzer(face,True,False,True).IsValid())
                path=Path(directory)/'bounded-torus.step'
                self.assertTrue(write_step(face,path,tolerance=1e-7))
                self.assertTrue(BRepCheck_Analyzer(raw_surface(path),True,False,True).IsValid())

    def test_non_crossing_and_complete_torus_supports_remain_analytic(self):
        from OCP.Geom import Geom_ToroidalSurface
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
        from recovery.portable_trims import _bounded_periodic_tori
        for bounds in ((.67,.71,.1,.2),(0.,2*math.pi,0.,2*math.pi)):
            surface=Geom_ToroidalSurface(gp_Ax3(),12.3,2.4)
            face=BRepBuilderAPI_MakeFace(surface,*bounds,1e-7).Face()
            self.assertEqual(_bounded_periodic_tori(face),[])
            self.assertIsInstance(BRep_Tool.Surface_s(face),Geom_ToroidalSurface)

if __name__=='__main__':unittest.main()


