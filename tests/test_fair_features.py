"""Independent source-only feature fixtures for sharp local negative regions."""
import unittest
import numpy as np
import trimesh
from recovery.fair_features import detect_recesses,recess_tool,audit_recess_material
from recovery.occ_tools import tessellate

class FairFeatureTests(unittest.TestCase):
    def test_shifted_rectangular_recess_recovers_four_sharp_walls(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.BRepClass3d import BRepClass3d_SolidClassifier
        from OCP.TopAbs import TopAbs_IN,TopAbs_OUT
        from OCP.gp import gp_Pnt
        offset=np.array([100.,-20.,10.])
        def box(origin,extent):return BRepPrimAPI_MakeBox(gp_Pnt(*map(float,offset+origin)),*map(float,extent)).Shape()
        upper=BRepAlgoAPI_Cut(box([0,0,4],[50,10,2]),box([24,2,3],[1,6,2.2])).Shape();lower=box([0,0,0],[50,10,1]);meshes=[]
        for shape in [upper,lower]:
            v,f,_=tessellate(shape,.03,.1);meshes.append(trimesh.Trimesh(v,f,process=True))
        mesh=trimesh.util.concatenate(meshes);profiles=[]
        for x in [105.,115.,135.,145.]:profiles.append(sorted(mesh.section([1,0,0],[x,0,0]).discrete,key=lambda p:p[:,2].mean())[-1])
        records=detect_recesses(mesh,profiles,.1);self.assertEqual(len(records),1)
        # User approximation tolerance must not hide an independently evidenced
        # 1.2-mm-deep source recess or make the feature check vacuously pass.
        for target in (.01,.4,1.):
            self.assertEqual(detect_recesses(mesh,profiles,target),records)
        tool,report=recess_tool(mesh,records[0]);self.assertTrue(report['kernel_checks']['closed_solid'])
        self.assertEqual(sorted(w['axis'] for w in report['sharp_walls']),['x','x','y','y'])
        for xyz,state in [([24.5,5,4.6],TopAbs_IN),([23.8,5,4.6],TopAbs_OUT),([24.5,1.8,4.6],TopAbs_OUT),([24.5,5,5.5],TopAbs_OUT)]:
            point=gp_Pnt(*map(float,offset+xyz));self.assertEqual(BRepClass3d_SolidClassifier(tool,point,1e-7).State(),state)
        self.assertEqual(report['ambiguous_source_rays'],0)
        self.assertGreater(report['protected_layer']['minimum_clearance_mm'],0)
        self.assertEqual(BRepClass3d_SolidClassifier(tool,gp_Pnt(*map(float,offset+[24.5,5,.5])),1e-7).State(),TopAbs_OUT)
        from recovery.fair_layered import boundary_genus
        from recovery.occ_tools import solid_checks
        protected=BRepAlgoAPI_Cut(lower,tool).Shape();self.assertEqual(boundary_genus(protected)['boundary_genus'],0);self.assertAlmostEqual(solid_checks(protected)['volume'],500.,places=6)
        self.assertTrue(audit_recess_material(mesh,upper,records,.1)['passed'])
        self.assertFalse(audit_recess_material(mesh,box([0,0,4],[50,10,2]),records,.1)['passed'])


    def test_actual_cad_overlap_guard_disjoint_intersection_and_containment(self):
        from recovery.fair_features import assert_tool_excludes_protected_body
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.gp import gp_Pnt
        def box(x,y,z,dx,dy,dz):return BRepPrimAPI_MakeBox(gp_Pnt(x,y,z),dx,dy,dz).Shape()
        body=box(0,0,0,10,10,1)
        disjoint=box(3,3,1.1,2,2,.5)
        report=assert_tool_excludes_protected_body(body,disjoint)
        self.assertTrue(report['passed']);self.assertEqual(report['overlap_closed_volume_mm3'],0)
        for tool in [box(3,3,.9,2,2,.5),box(3,3,.2,2,2,.5),box(-1,-1,-1,12,12,3)]:
            with self.subTest(tool=tool),self.assertRaisesRegex(ValueError,'intersects protected'):
                assert_tool_excludes_protected_body(body,tool)

    def test_source_safe_floor_cannot_cut_fitted_base_overshoot(self):
        from recovery.fair_features import assert_tool_excludes_protected_body
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.gp import gp_Pnt
        source_lower=BRepPrimAPI_MakeBox(gp_Pnt(0,0,0),10,10,1).Shape()
        fitted_lower=BRepPrimAPI_MakeBox(gp_Pnt(0,0,0),10,10,1.15).Shape()
        cutter=BRepPrimAPI_MakeBox(gp_Pnt(3,3,1.1),2,2,.5).Shape()
        self.assertTrue(assert_tool_excludes_protected_body(source_lower,cutter)['passed'])
        with self.assertRaisesRegex(ValueError,'intersects protected'):
            assert_tool_excludes_protected_body(fitted_lower,cutter)

    def test_unresolved_protected_body_fails_closed(self):
        from recovery.fair_features import assert_tool_excludes_protected_body
        from OCP.TopoDS import TopoDS_Shape
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        with self.assertRaisesRegex(ValueError,'valid nonnull'):
            assert_tool_excludes_protected_body(TopoDS_Shape(),BRepPrimAPI_MakeBox(1,1,1).Shape())

if __name__=='__main__':unittest.main()

