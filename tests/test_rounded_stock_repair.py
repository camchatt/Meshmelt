"""Regression coverage for bounded cross-platform rounded-stock repair."""
import tempfile
from pathlib import Path
import unittest
import cadquery as cq
import numpy as np
import trimesh

from recovery.mesh_crossing_repair import validate_candidate
from recovery.rounded_stock_repair import repair_candidate


def noisy_stock(kind):
    plate=cq.Workplane("XY").box(32,28,6)
    if kind=="boss":
        part=plate.faces(">Z").workplane().center(2.,-1.).circle(5.3).extrude(7.)
        part=part.edges(cq.NearestToPointSelector((2.,-1.,3.))).fillet(1.3).val()
    else:
        stock=plate.val()
        ball=cq.Solid.makeSphere(6.,cq.Vector(2.,-1.,2.85),angleDegrees1=-90,angleDegrees2=90)
        cap=ball.intersect(cq.Solid.makeBox(32.,28.,8.,cq.Vector(-16.,-14.,3.)))
        part=stock.fuse(cap).clean()
    vertices,triangles=part.tessellate(.025,.19)
    m=trimesh.Trimesh([p.toTuple() for p in vertices],triangles,process=True)
    m.update_faces(m.nondegenerate_faces() & m.unique_faces())
    m.remove_unreferenced_vertices()
    v,f=trimesh.remesh.subdivide_to_size(m.vertices,m.faces,1.)
    v=v+np.random.default_rng(656).normal(0.,.022,v.shape)
    return trimesh.Trimesh(v,f,process=True)


class RoundedStockRepairTests(unittest.TestCase):
    def test_source_supported_dome_and_boss_keep_closed_topology(self):
        for kind in ("dome","boss"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as td:
                folder=Path(td);mesh=noisy_stock(kind)
                before=mesh.vertices.copy()
                candidate,info=repair_candidate(mesh,folder)
                self.assertIsNotNone(candidate,info)
                self.assertEqual(candidate.euler_number,2)
                path=folder/"candidate.stl";candidate.export(path)
                report=validate_candidate(mesh,path,"rounded_stock_surface")
                self.assertTrue(report["accepted"],report.get("reason"))
                self.assertTrue(report["boundary_retention"]["single_body_topology_preserved"])
                self.assertFalse(report["crossing_audit"]["hits"])
                self.assertFalse(report["adjacent_crossing_audit"]["hits"])
                np.testing.assert_array_equal(mesh.vertices,before)

    def test_disconnected_input_declined(self):
        a=trimesh.creation.box([8,8,2]);b=a.copy();b.apply_translation([20,0,0])
        with tempfile.TemporaryDirectory() as td:
            candidate,detail=repair_candidate(trimesh.util.concatenate([a,b]),Path(td))
            self.assertIsNone(candidate)
            self.assertFalse(detail["supported"])

if __name__=="__main__":unittest.main()
