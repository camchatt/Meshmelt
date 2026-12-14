import unittest
from types import SimpleNamespace
import trimesh
import numpy as np
from recovery.clean_auto import supported_stock, isolated_creases, compact_stock


class CleanAutoTests(unittest.TestCase):
    def test_rotated_stock(self):
        mesh = trimesh.creation.box([25, 32, 7])
        mesh.apply_transform(trimesh.transformations.rotation_matrix(.73,[1,2,3]))
        self.assertTrue(supported_stock(mesh))
        self.assertFalse(supported_stock(trimesh.creation.cylinder(radius=3, height=2)))
        self.assertFalse(supported_stock(trimesh.creation.icosphere()))

    def test_round_wall_is_not_a_crease(self):
        for k in (16, 64):
            mesh = trimesh.creation.cylinder(radius=5, height=10, sections=k)
            regions = [SimpleNamespace(tris=ids,kind='plane',unresolved=True)
                       for ids in mesh.facets]
            self.assertIsNone(isolated_creases(mesh,regions))

    def test_isolated_roof_crease(self):
        ring = np.array([[0,0],[10,0],[10,3],[5,4],[0,3]])
        mesh = trimesh.creation.extrude_triangulation(ring, np.array([[0,1,2],[0,2,3],[0,3,4]]), 8)
        regions = [SimpleNamespace(tris=ids,kind='plane',
                    unresolved=bool(mesh.face_normals[ids[0],1]>.9)) for ids in mesh.facets]
        self.assertEqual(isolated_creases(mesh,regions)['isolated_creases'],1)
        mesh.vertices[3,1] += .05
        self.assertIsNone(isolated_creases(mesh,regions))

    def test_mixed_or_failed_stock_does_not_short_circuit(self):
        q = dict(step_quality=dict(surface_type_counts={'plane':10,'cylinder':2}),
                 acceptance=dict(accepted=True))
        report = dict(faces_fallback=0, unresolved_faces=0)
        self.assertTrue(compact_stock(q,report,500))
        self.assertFalse(compact_stock(q,dict(report,unresolved_faces=1),500))
        self.assertFalse(compact_stock(q,dict(report,faces_fallback=1),500))
        q['acceptance']['accepted']=False
        self.assertFalse(compact_stock(q,report,500))
