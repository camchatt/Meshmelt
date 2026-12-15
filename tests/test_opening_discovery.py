"""Rigid-pose invariance and topology boundaries for evidence-only discovery."""
import unittest
import numpy as np
import trimesh
import cadquery as cq
from recovery.opening_refit.discovery import discover


def mesh_of(shape):
    vertices,faces=shape.tessellate(.01,.15)
    mesh=trimesh.Trimesh([v.toTuple() for v in vertices],faces,process=True)
    mesh.update_faces(mesh.nondegenerate_faces());mesh.remove_unreferenced_vertices()
    return mesh


def part():
    solid=cq.Workplane('XY').box(36,24,8,centered=(False,False,False))
    solid=solid.cut(cq.Workplane('XY').center(8,8).circle(2).extrude(10))
    solid=solid.cut(cq.Workplane('XY').center(24,16).slot2D(9,3,angle=27).extrude(10))
    return mesh_of(solid.val())


class DiscoveryTests(unittest.TestCase):
    def test_rigid_transform_preserves_recognition(self):
        original=part();vertices=original.vertices.copy();faces=original.faces.copy()
        moved=original.copy();transform=trimesh.transformations.rotation_matrix(.617,[1,2,-3])
        transform[:3,3]=[23,-19,7];moved.apply_transform(transform)
        a,b=discover(original),discover(moved)
        self.assertEqual(a['status'],'measured');self.assertEqual(b['status'],'measured')
        def signature(report):
            return sorted((q['kind'],round(q.get('radius_mm',0),3),round(q.get('half_length_mm',0),3)) for q in report['openings'])
        self.assertEqual(signature(a),signature(b))
        self.assertEqual(len(a['connections']),2);self.assertEqual(len(b['connections']),2)
        self.assertEqual(sum(q['kind']=='circle' for q in a['openings']),2)
        self.assertEqual(sum(q['kind']=='capsule' for q in a['openings']),2)
        np.testing.assert_array_equal(vertices,original.vertices);np.testing.assert_array_equal(faces,original.faces)
        centers=np.array([q['center_world_mm'] for q in a['openings']])
        expected=trimesh.transform_points(centers,transform)
        actual=np.array([q['center_world_mm'] for q in b['openings']])
        self.assertLess(np.max(np.min(np.linalg.norm(expected[:,None]-actual[None,:],axis=2),axis=1)),.001)

    def test_blind_pocket_is_not_paired_through_wall(self):
        solid=cq.Workplane('XY').box(32,24,8,centered=(False,False,False))
        solid=solid.cut(cq.Workplane('XY').workplane(offset=3).center(12,12).circle(3).extrude(8))
        report=discover(mesh_of(solid.val()))
        self.assertEqual(report['connections'],[])
        self.assertFalse(any(q['through'] for q in report['cylindrical_walls']))

    def test_open_mesh_declines_without_geometry_change(self):
        mesh=part();mesh.update_faces(np.arange(len(mesh.faces))!=0)
        self.assertEqual(discover(mesh)['status'],'unsupported')

    def test_budget_declines_honestly(self):
        self.assertEqual(discover(part(),max_triangles=1)['status'],'unsupported')

if __name__=='__main__':unittest.main()
