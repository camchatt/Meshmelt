"""CPU-only reuse must preserve native distance, triangle ID and closest point."""
import unittest
import numpy as np
import trimesh
from recovery.validation import DistanceIndex,ValidationReuse,distances,digest
from pathlib import Path
import tempfile


class CpuDistanceIndexTests(unittest.TestCase):
    def test_known_mesh_queries_are_bit_identical_including_ties(self):
        for mesh in (trimesh.creation.box(),trimesh.creation.icosphere(subdivisions=2),trimesh.creation.cylinder(radius=3,height=5,sections=24)):
            rng=np.random.default_rng(73)
            points=np.vstack((mesh.vertices,mesh.triangles_center,[[0,0,0]],rng.normal(size=(500,3))*5))
            index=DistanceIndex(mesh.vertices,mesh.faces)
            expected=distances(points,mesh.vertices,mesh.faces)
            for _ in range(2):
                actual=index.query(points)
                for reference,value in zip(expected,actual):np.testing.assert_array_equal(reference,value)

    def test_index_owns_immutable_snapshot_after_caller_edits_mesh(self):
        mesh=trimesh.creation.box();vertices=np.array(mesh.vertices);faces=np.array(mesh.faces)
        queries=np.array([[0,0,0],[1,2,3]],float);index=DistanceIndex(vertices,faces)
        expected=index.query(queries);vertices[:]=100;faces[:]=0
        for before,after in zip(expected,index.query(queries)):np.testing.assert_array_equal(before,after)
        self.assertFalse(index._vertices.flags.writeable);self.assertFalse(index._faces.flags.writeable)

    def test_invalid_snapshots_and_nonfinite_queries_are_rejected(self):
        for vertices,faces in (([],[]),([[0,0,0]],[[0,1,2]]),([[float('nan'),0,0]],[[0,0,0]])):
            with self.assertRaises(ValueError):DistanceIndex(vertices,faces)
        mesh=trimesh.creation.box();index=DistanceIndex(mesh.vertices,mesh.faces)
        with self.assertRaises(ValueError):index.query([[float('inf'),0,0]])

    def test_job_reuse_is_keyed_by_artifact_content_and_deflection(self):
        mesh=trimesh.creation.box()
        with tempfile.TemporaryDirectory() as temporary:
            path=Path(temporary)/'candidate.step';path.write_bytes(b'immutable artifact 1')
            reuse=ValidationReuse();index=reuse.capture(digest(path),.001,mesh.vertices,mesh.faces)
            self.assertIs(reuse.lookup(path,.001),index)
            self.assertIsNone(reuse.lookup(path,.025))
            with self.assertRaises(ValueError):index.vertices.setflags(write=True)
            path.write_bytes(b'different artifact 2');self.assertIsNone(reuse.lookup(path,.001))
            self.assertIsNone(ValidationReuse().lookup(path,.001))

    def test_parametric_validation_report_is_identical_with_owned_proxy_reuse(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
        from OCP.BRepMesh import BRepMesh_IncrementalMesh
        from OCP.StlAPI import StlAPI_Writer
        from mesh2cad.brep import write_step
        from recovery.validation import validate
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);source=root/'cylinder.stl';step=root/'cylinder.step'
            shape=BRepPrimAPI_MakeCylinder(3.,5.).Shape()
            BRepMesh_IncrementalMesh(shape,.001,False,.1,True);self.assertTrue(StlAPI_Writer().Write(shape,str(source)))
            self.assertTrue(write_step(shape,str(step)));before=source.read_bytes()
            ordinary=validate(source,step,samples=500);reuse=ValidationReuse()
            reused=validate(source,step,samples=500,reuse=reuse)
            self.assertEqual(ordinary,reused);self.assertEqual(before,source.read_bytes())
            self.assertIsNotNone(reuse.lookup(step,.001))

if __name__=='__main__':unittest.main()
