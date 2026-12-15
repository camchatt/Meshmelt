"""Crossing fitted trims must be repaired as shared boundaries, never silently accepted."""
import unittest
from types import SimpleNamespace
from OCP.Geom import Geom_ToroidalSurface
from OCP.gp import gp_Ax3,gp_Pnt,gp_Dir,gp_Pnt2d
from OCP.GCE2d import GCE2d_MakeSegment
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeFace
from OCP.BRepLib import BRepLib
from mesh2cad.brep import Builder

class TorusTrimTests(unittest.TestCase):
    def face(self,coords):
        surf=Geom_ToroidalSurface(gp_Ax3(gp_Pnt(),gp_Dir(0,0,1)),5,1)
        builder=Builder.__new__(Builder);builder.edges={};builder.poly_chains=set()
        wire=BRepBuilderAPI_MakeWire()
        for i in range(4):
            curve=GCE2d_MakeSegment(gp_Pnt2d(*coords[i]),gp_Pnt2d(*coords[(i+1)%4])).Value()
            edge=BRepBuilderAPI_MakeEdge(curve,surf).Edge()
            BRepLib.BuildCurve3d_s(edge);wire.Add(edge);builder.edges[i]=edge
        face=BRepBuilderAPI_MakeFace(surf,wire.Wire(),True).Face()
        builder.loops={0:[[(i,True) for i in range(4)]]}
        return builder,face

    def test_crossing_torus_boundaries_identify_both_shared_chains(self):
        builder,face=self.face([(1.,1.),(2.,2.),(1.,2.),(2.,1.)])
        self.assertEqual(builder._crossing_trim_chains(face,0),{0,2})

    def test_periodic_seam_patch_and_shared_endpoints_are_not_crossings(self):
        builder,face=self.face([(6.,.5),(6.5,.5),(6.5,1.5),(6.,1.5)])
        self.assertEqual(builder._crossing_trim_chains(face,0),set())

    def test_unmeshable_trim_requests_shared_boundary_repair(self):
        builder,face=self.face([(1.,1.),(2.,2.),(1.,2.),(2.,1.)])
        region=SimpleNamespace(kind='torus')
        builder.regions=[region];builder.ctol=.001;builder._sag=lambda region:.01
        builder.chains=[{'regions':(0,-1)} for _ in range(4)]
        builder.report={};builder._trim_polyline_requests=set();builder._trim_support_for_chain={}
        self.assertFalse(builder._geom_ok(face,region))
        self.assertEqual(builder._trim_polyline_requests,{0,2})
        self.assertEqual(builder.report['trim_boundary_repairs'][0]['kind'],'torus')

    def test_parameter_sync_preserves_shared_3d_curves_and_is_idempotent(self):
        from OCP.BRep import BRep_Builder
        from OCP.BRepCheck import BRepCheck_Analyzer
        builder,face=self.face([(6.,.5),(6.5,.5),(6.5,1.5),(6.,1.5)])
        builder.B=BRep_Builder();builder.ctol=.001
        builder.regions=[SimpleNamespace(kind='torus')]
        builder.chains=[{'regions':(0,-1)} for _ in range(4)]
        builder.poly_chains=set(range(4));builder._sag=lambda region:.01
        builder._chain_edges=lambda cid,forward:[builder.edges[cid]]
        builder.report={'trim_boundary_repairs':[{'chains':list(range(4))}]}
        builder._repair_trim_parameters();builder._repair_trim_parameters()
        records=builder.report['trim_parameter_repairs']
        self.assertEqual(len(records),4)
        self.assertTrue(all(r['curve_change_mm']==0 for r in records))
        self.assertTrue(all(r['after_tolerance_mm']<=r['allowed_tolerance_mm'] for r in records))
        self.assertTrue(BRepCheck_Analyzer(face,True,True,True).IsValid())

    def test_uv_repair_projects_only_cad_vertices_and_survives_step_roundtrip(self):
        import tempfile
        import numpy as np
        from pathlib import Path
        from OCP.BRep import BRep_Builder
        from OCP.BRepCheck import BRepCheck_Analyzer
        from mesh2cad.brep import write_step
        from recovery.occ_tools import read_step,faces_of
        surface=Geom_ToroidalSurface(gp_Ax3(gp_Pnt(),gp_Dir(0,0,1)),5,1)
        uv=[(6.,.5),(6.5,.6),(6.4,1.5),(6.1,1.6)]
        original=np.array([[p.X(),p.Y(),p.Z()+1e-4] for p in (surface.Value(*p) for p in uv)])
        source=original.copy();builder=Builder.__new__(Builder)
        builder.V=source.copy();builder.tol=builder.ctol=.001;builder.vtol=1e-5
        builder.B=BRep_Builder();builder.vtx={};builder.seg_edges={};builder.report={}
        builder.regions=[SimpleNamespace(kind='torus')]
        builder._surface=lambda region:(surface,None)
        builder.chains=[{'verts':[i,(i+1)%4],'regions':(0,-1)} for i in range(4)]
        builder._trim_support_for_chain={i:0 for i in range(4)};builder._trim_support_edges={}
        for i in range(4):builder._vertex(i)
        builder._prepare_trim_support_edges(set(range(4)))
        wire=BRepBuilderAPI_MakeWire()
        for i in range(4):wire.Add(builder._seg_edge(i,(i+1)%4))
        face=builder._wire_face(surface,[wire.Wire()])
        self.assertIsNotNone(face)
        self.assertTrue(BRepCheck_Analyzer(face,True,True,True).IsValid())
        self.assertTrue(all(r['displacement_mm']<=r['allowed_mm'] for r in builder.report['trim_vertex_projections']))
        np.testing.assert_array_equal(source,original)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'torus-trim.step';self.assertTrue(write_step(face,path))
            self.assertTrue(BRepCheck_Analyzer(faces_of(read_step(path))[0],True,True,True).IsValid())

    def test_projection_budget_is_cumulative_across_shared_supports(self):
        import numpy as np
        from OCP.Geom import Geom_Plane
        from OCP.gp import gp_Pln
        from OCP.BRep import BRep_Builder
        builder=Builder.__new__(Builder);builder.V=np.array([[0.,0,0],[1.,0,0]])
        builder.tol=builder.ctol=.0001;builder.B=BRep_Builder();builder.vtx={}
        builder.seg_edges={};builder._trim_support_edges={};builder.report={}
        builder.regions=[SimpleNamespace(kind='plane'),SimpleNamespace(kind='plane')]
        supports=[Geom_Plane(gp_Pln(gp_Pnt(0,0,z),gp_Dir(0,0,1))) for z in (.0006,.0012)]
        builder._surface=lambda region:(supports[0 if region is builder.regions[0] else 1],None)
        builder.chains=[{'verts':[0,1],'regions':(i,-1)} for i in range(2)]
        builder._trim_support_for_chain={0:0,1:1}
        builder._prepare_trim_support_edges({0})
        with self.assertRaisesRegex(RuntimeError,'exceeds existing curve budget'):
            builder._prepare_trim_support_edges({1})
        np.testing.assert_allclose(builder.V[:,2],.0006)

    def test_geometry_index_uses_immutable_source_when_cad_vertices_move(self):
        import numpy as np
        from unittest.mock import patch
        builder,face=self.face([(6.,.5),(6.5,.5),(6.5,1.5),(6.,1.5)])
        region=SimpleNamespace(kind='torus');builder.regions=[region]
        builder.ctol=.001;builder._sag=lambda region:.01
        builder.chains=[{'regions':(0,-1)} for _ in range(4)]
        builder.F=np.array([[0,1,2]]);builder.V=np.ones((3,3))
        source=np.zeros((3,3));builder.m=SimpleNamespace(vertices=source)
        class Tree:
            def init(self,vertices,faces):self.indexed=vertices.copy()
            def squared_distance(self,vertices,faces,points):
                np.testing.assert_array_equal(vertices,self.indexed)
                return np.zeros(len(points)),None,None
        with patch('igl.AABB',Tree):
            self.assertTrue(builder._geom_ok(face,region))
            builder.V[:]=9
            self.assertTrue(builder._geom_ok(face,region))
        np.testing.assert_array_equal(builder._geometry_reference_vertices,source)
        self.assertIsNot(builder._geometry_reference_vertices,source)

if __name__=='__main__':unittest.main()
