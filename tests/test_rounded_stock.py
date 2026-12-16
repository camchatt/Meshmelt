import tempfile
from pathlib import Path
import unittest

import cadquery as cq
import numpy as np
import trimesh
from OCP.BRepCheck import BRepCheck_Analyzer

from recovery.editability import checked_edit_export
from recovery.occ_tools import faces_of, face_info
from recovery.rounded_stock_fit import build


def stock_with_offset_round_feature():
    plate = cq.Workplane("XY").box(36.0, 29.0, 6.5)
    body = plate.faces(">Z").workplane().center(4.1, -2.6).circle(5.5).extrude(8.3)
    body = body.edges(cq.NearestToPointSelector((4.1, -2.6, 3.25))).fillet(1.35)
    vertices, triangles = body.val().tessellate(.015, .14)
    mesh = trimesh.Trimesh([point.toTuple() for point in vertices], triangles, process=True)
    vertices, triangles = trimesh.remesh.subdivide_to_size(mesh.vertices, mesh.faces, 1.15)
    noisy = vertices + np.random.default_rng(184).normal(0., .012, vertices.shape)
    return trimesh.Trimesh(noisy, triangles, process=True)


class RoundedStockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mesh = stock_with_offset_round_feature()

    def test_tangent_fillet_export_and_through_feature_cut_pass_raw_strict(self):
        shape, measurements = build(self.mesh, .1)
        self.assertIsNotNone(shape, measurements)
        self.assertEqual(measurements["kind"], "filleted_cylinder")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            original, report = checked_edit_export(shape, path / "stock.step")
            self.assertTrue(report["initial_raw_exact_valid"])
            self.assertTrue(report["final_raw_exact_valid"])
            self.assertEqual(len(faces_of(original)), 9)
            face_types = [face_info(face)["type"] for face in faces_of(original)]
            self.assertIn("torus", face_types)
            self.assertIn("cylinder", face_types)
            cutter = cq.Solid.makeBox(30, 40, 20, cq.Vector(4.1, -20, -5))
            cut = cq.Shape.cast(original).cut(cutter)
            edited, report = checked_edit_export(cut.wrapped, path / "stock-cut.step")
            self.assertTrue(report["initial_raw_exact_valid"])
            self.assertTrue(BRepCheck_Analyzer(edited, True, False, True).IsValid())

    def test_boundary_samples_change_curve_fit_and_keep_stock_dimensions(self):
        adj = self.mesh.face_adjacency
        centers = self.mesh.triangles_center
        feature_neighborhood = (centers[:, 2] > 3.7) & (centers[:, 2] < 4.8)
        marked = adj[feature_neighborhood[adj].all(axis=1)][::19]
        self.assertGreater(len(marked), 0)
        old, geometry = build(self.mesh, .1)
        current, guided = build(self.mesh, .1, blocked_adjacency=marked)
        self.assertIsNotNone(old, geometry)
        self.assertIsNotNone(current, guided)
        self.assertEqual(guided["stock_bounds"], geometry["stock_bounds"])
        self.assertGreater(guided["excluded_boundary_vertices"], 0)
        self.assertLess(guided["curved_fit_vertices"], geometry["curved_fit_vertices"])
        self.assertNotEqual(guided["parameters"], geometry["parameters"])

    def test_disconnected_stock_does_not_select_the_bounded_route(self):
        one = trimesh.creation.box([8, 9, 2])
        two = one.copy()
        two.apply_translation([20, 0, 0])
        shape, report = build(trimesh.util.concatenate((one, two)), .1)
        self.assertIsNone(shape)
        self.assertFalse(report["supported"])
