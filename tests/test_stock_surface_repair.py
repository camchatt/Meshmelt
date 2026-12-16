import tempfile
from pathlib import Path
import unittest

import cadquery as cq
import numpy as np
import trimesh

from recovery.mesh_crossing_repair import digest, repair_crossings, validate_candidate
from recovery.mesh_intersections import check_source_file
from recovery.stock_surface_repair import _shared_ring_mesh, fit_supports, repair_candidate


class CountersunkStockRepairTests(unittest.TestCase):
    def test_independent_noisy_offset_hole_passes_serialized_checks(self):
        # Kernel-derived samples from a separate rectangular stock, with an
        # off-center countersink and independent noise on the welded vertices.
        plate = cq.Workplane("XY").box(27.0, 19.0, 5.8)
        part = plate.faces(">Z").workplane().center(2.7, -1.8).cskHole(4.8, 8.4, 100.0)
        vertices, faces = part.val().tessellate(.025, .19)
        coarse = trimesh.Trimesh([vertex.toTuple() for vertex in vertices], faces, process=True)
        vertices, faces = trimesh.remesh.subdivide_to_size(coarse.vertices, coarse.faces, 1.3)
        vertices += np.random.default_rng(583).normal(0., .028, vertices.shape)
        noisy = trimesh.Trimesh(vertices, faces, process=True)
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            source, destination = folder / "input.stl", folder / "repaired.stl"
            noisy.export(source)
            before = digest(source)
            result = repair_crossings(source, destination, folder / "repair.json", backends=["stock_surface"])
            self.assertEqual(result["status"], "ready", result["attempts"][-1].get("error"))
            self.assertEqual(digest(source), before)
            proof = result["validation"]
            self.assertTrue(proof["boundary_retention"]["single_through_topology_preserved"])
            self.assertTrue(proof["boundary_retention"]["passed"])
            self.assertFalse(proof["crossing_audit"]["hits"])
            self.assertFalse(proof["adjacent_crossing_audit"]["hits"])
            self.assertTrue(check_source_file(destination, folder / "check.json")["passed"])
            mesh = trimesh.load(destination, force="mesh", process=True)
            support, diagnostic = fit_supports(mesh)
            self.assertIsNotNone(support, diagnostic)
            self.assertAlmostEqual(2 * support["bore_radius"], 4.8, delta=.15)
            self.assertAlmostEqual(support["center_xy"][0], 2.7, delta=.12)
            self.assertAlmostEqual(support["center_xy"][1], -1.8, delta=.12)

    def test_resampling_cannot_move_the_hole_throughstock(self):
        supports = {
            "bounds": [[-14., -9., -3.], [14., 9., 3.]],
            "center_xy": [2.7, -1.8], "bore_radius": 2.4, "top_radius": 4.2, "join_z": 1.3,
        }
        original = _shared_ring_mesh(supports)
        offset = _shared_ring_mesh(dict(supports, center_xy=[1.4, -1.8]))
        self.assertEqual(original.euler_number, offset.euler_number)
        np.testing.assert_allclose(original.bounds, offset.bounds, atol=1e-10)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "offset.stl"
            offset.export(path)
            report = validate_candidate(original, path, "stock_surface")
            self.assertFalse(report["accepted"])
            self.assertIn("surface retention", report["reason"])

    def test_solid_stock_without_a_bore_is_declined(self):
        mesh = trimesh.creation.box(extents=[20, 12, 3])
        remesh, diagnostics = repair_candidate(mesh)
        self.assertIsNone(remesh)
        self.assertIn("genus-one", diagnostics["reason"])


if __name__ == "__main__":
    unittest.main()
