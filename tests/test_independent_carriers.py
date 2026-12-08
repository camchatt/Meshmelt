"""Independent source supports and non-ring torus domains remain explicit."""
import unittest,hashlib
from types import SimpleNamespace
import numpy as np
import trimesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut,BRepAlgoAPI_Fuse
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.gp import gp_Ax2,gp_Pnt,gp_Dir
from recovery.occ_tools import tessellate
from recovery.conforming import build_candidate
from recovery.conforming_surfaces import analytic_patch
from mesh2cad.segment import Segmenter


def sleeve():
    first=BRepPrimAPI_MakeCylinder(10.,4.).Shape()
    second=BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0.,0.,4.),gp_Dir(0.,0.,1.)),8.,5.).Shape()
    shape=BRepAlgoAPI_Fuse(first,second).Shape()
    shape=BRepAlgoAPI_Cut(shape,BRepPrimAPI_MakeCylinder(4.,12.).Shape()).Shape()
    vertices,faces,_=tessellate(shape,.002,.1)
    return trimesh.Trimesh(vertices,faces,process=True)


class IndependentCarrierTests(unittest.TestCase):
    def test_disjoint_cylinders_preserve_source_and_analytic_coverage_in_two_frames(self):
        for rotated in (False,True):
            with self.subTest(rotated=rotated):
                mesh=sleeve()
                if rotated:
                    mesh.apply_transform(trimesh.transformations.rotation_matrix(.67,[2.,-1.,3.]));mesh.apply_translation([31.,-17.,9.])
                before=hashlib.sha256(mesh.vertices.tobytes()+mesh.faces.tobytes()).hexdigest()
                shape,report=build_candidate(mesh,Segmenter(mesh).run(),.01)
                self.assertTrue(BRepCheck_Analyzer(shape,True,False,True).IsValid())
                self.assertGreaterEqual(report['selected_surface_counts']['cylinder'],3)
                self.assertAlmostEqual(report['source_recovered_area_pct'],100.,places=8)
                self.assertFalse(report['shared_intersections'])
                self.assertTrue(any(r['method']=='independent_source_qualified_support' for r in report['accepted_regions']))
                self.assertFalse(any(r['method']=='coupled_analytic_intersection' for r in report['accepted_regions']))
                self.assertEqual(hashlib.sha256(mesh.vertices.tobytes()+mesh.faces.tobytes()).hexdigest(),before)

    def test_region_budget_counts_attempted_patches_and_retains_the_existing_cap(self):
        from recovery.conforming import construction_region_count,UnsupportedConforming
        singleton=SimpleNamespace(kind='plane',tris=[0])
        patch=SimpleNamespace(kind='plane',tris=[0,1])
        rows=[singleton]*5569+[patch]*7106
        self.assertEqual(construction_region_count(rows),7106)
        self.assertEqual(len(rows),12675)
        with self.assertRaisesRegex(UnsupportedConforming,'resource limit'):
            build_candidate(SimpleNamespace(faces=[None]),[patch]*12001,.01)
        with self.assertRaisesRegex(UnsupportedConforming,'resource limit'):
            build_candidate(SimpleNamespace(faces=[None]*150001),[singleton],.01)

    def test_nonregular_torus_domains_decline_before_construction(self):
        for major,minor in ((.2,2.),(2.,2.)):
            region=SimpleNamespace(kind='torus',prim=SimpleNamespace(R=major,r=minor))
            with self.assertRaisesRegex(ValueError,'preserve source patches'):
                analytic_patch(None,region)

if __name__=='__main__':unittest.main()
