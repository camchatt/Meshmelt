"""Bounded shared stock support correction; evaluation CAD never enters fitting."""
import copy,hashlib,json,tempfile,unittest
from pathlib import Path
import numpy as np
import trimesh
from scipy.spatial.transform import Rotation
from mesh2cad.fit import couple_revolution_supports
from mesh2cad.segment import Segmenter,load_mesh
from mesh2cad.brep import Builder
from recovery.convert import convert_mesh
from recovery.editability import exercise_step
from recovery.occ_tools import tessellate
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox,BRepPrimAPI_MakeCylinder
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.gp import gp_Pnt,gp_Dir,gp_Ax2

FIXTURE=Path(__file__).parent/'fixtures'/'shared_stock'

class SharedStockTests(unittest.TestCase):
    def test_both_original_sources_normal_conversion_and_four_strict_edits(self):
        provenance=json.loads((FIXTURE/'provenance.json').read_text())
        with tempfile.TemporaryDirectory() as directory:
            for variant in ('fine','3axis'):
                source=FIXTURE/variant;folder=Path(directory)/variant;folder.mkdir()
                before=hashlib.sha256((source/'input.stl').read_bytes()).hexdigest()
                expected=next(r for r in provenance['cases'] if r['id'].endswith('-'+variant))
                self.assertEqual(before,expected['source_sha256'])
                quality=convert_mesh(source/'input.stl',folder/'candidate.step',policy='analytic',samples=500)
                self.assertTrue(quality['acceptance']['accepted'])
                self.assertEqual(quality['step_quality']['surface_type_counts'],{'cylinder':7,'plane':6})
                construction=json.loads((folder/'candidate.construction.json').read_text())
                self.assertEqual(construction['faces_fallback'],0)
                report=construction['coupled_supports']
                self.assertTrue(report['stock_tangent_generators'])
                self.assertLessEqual(report['max_construction_vertex_displacement_mm'],report['fit_budget_mm'])
                self.assertLessEqual(report['orthogonal_stock_frame']['max_sampled_support_change_mm'],report['fit_budget_mm'])
                edits=exercise_step(folder/'candidate.step',folder/'edits',source/'reference.step')
                for operation in edits['operations']:self.assertTrue(operation['passed'],operation)
                self.assertEqual(before,hashlib.sha256((source/'input.stl').read_bytes()).hexdigest())

    def test_arbitrary_rigid_transforms_bound_supports_and_preserve_all_source_arrays(self):
        # Rotate fitted regions with the exact same matrix as source vertices;
        # this isolates support correction equivariance from segmentation.
        mesh=load_mesh(str(FIXTURE/'3axis'/'input.stl'));seg=Segmenter(mesh);regions=seg.run()
        for axis in ([.31,-.72,.44],[-.49,.21,.83],[.57,.67,-.15]):
            rotation=Rotation.from_rotvec(axis).as_matrix();translation=np.array([3.1,-7.7,11.3])
            moved=mesh.copy();moved.vertices=np.asarray(mesh.vertices)@rotation.T+translation
            fitted=copy.deepcopy(regions)
            for region in fitted:
                prim=region.prim;prim.o=prim.o@rotation.T+translation
                if region.kind=='plane':prim.n=prim.n@rotation.T
                else:prim.a=prim.a@rotation.T
            vertices=moved.vertices.copy();faces=moved.faces.copy();original=copy.deepcopy(fitted)
            output,construction,report=couple_revolution_supports(moved,fitted,seg.tol)
            self.assertIn('stock_seam_basis',report)
            self.assertLessEqual(np.linalg.norm(construction-vertices,axis=1).max(),seg.tol)
            frame=np.asarray(report['orthogonal_stock_frame']['basis'])
            np.testing.assert_allclose(frame@frame.T,np.eye(3),atol=1e-12,rtol=0)
            builder=Builder(moved,fitted,seg.tol)
            for i,region in enumerate(output):
                ids=np.unique(faces[region.tris]);q=vertices[ids]
                self.assertLessEqual(np.abs(region.prim.dist(q)).max(),seg.tol)
                self.assertLessEqual(np.abs(region.prim.dist(q)-original[i].prim.dist(q)).max(),seg.tol)
                if region.kind=='cylinder':
                    seam=builder._seam_x(region.prim.a)
                    self.assertAlmostEqual(float(seam@region.prim.a),0.,places=12)
                    self.assertGreater(max(abs(frame[0]@seam),abs(frame[1]@seam)),1.-1e-12)
                for key,value in original[i].prim.params().items():
                    np.testing.assert_array_equal(fitted[i].prim.params()[key],value)
            np.testing.assert_array_equal(moved.vertices,vertices);np.testing.assert_array_equal(moved.faces,faces)
            self.assertFalse(np.shares_memory(construction,moved.vertices))

    def square_bores(self,angle):
        stock=BRepPrimAPI_MakeBox(gp_Pnt(-10.,-9.,-4.),20.,18.,8.).Shape()
        for direction,radius in (([0.,0.,1.],1.2),([np.cos(angle),0.,np.sin(angle)],2.3)):
            a=np.asarray(direction);tool=BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*(-30*a)),gp_Dir(*a)),radius,60.).Shape()
            stock=BRepAlgoAPI_Cut(stock,tool).Shape()
        vertices,faces,_=tessellate(stock,.002,.1)
        return trimesh.Trimesh(vertices,faces,process=True)

    def test_square_stock_and_genuine_obliquity_decline_additional_correction(self):
        for angle in (0.,.12):
            mesh=self.square_bores(angle);seg=Segmenter(mesh);regions=seg.run()
            before=mesh.vertices.copy();_,_,report=couple_revolution_supports(mesh,regions,seg.tol)
            self.assertNotIn('orthogonal_stock_frame',report)
            self.assertNotIn('stock_seam_basis',report)
            np.testing.assert_array_equal(mesh.vertices,before)

    def test_support_change_outside_original_fit_budget_is_declined(self):
        mesh=load_mesh(str(FIXTURE/'3axis'/'input.stl'));seg=Segmenter(mesh);regions=seg.run()
        largest=max((r for r in regions if r.kind=='cylinder'),key=lambda r:len(r.tris))
        axis=largest.prim.a.copy();largest.prim.a=Rotation.from_rotvec([.003,.004,-.002]).apply(axis)
        _,_,report=couple_revolution_supports(mesh,regions,seg.tol)
        self.assertNotIn('orthogonal_stock_frame',report);self.assertNotIn('stock_seam_basis',report)

if __name__=='__main__':unittest.main()
