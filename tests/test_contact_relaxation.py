import unittest
import numpy as np
import trimesh

from recovery.contact_relaxation import restore_source_geometry
from recovery.mesh_intersections import nonadjacent_crossings


class LocalContactTest(unittest.TestCase):
    def test_existing_correction_only_moves_vertices_needed_to_separate_contact(self):
        fixed = trimesh.creation.icosphere(subdivisions=2, radius=1)
        moving = fixed.copy()
        moving.apply_translation([1.98, .004, .006])
        source = trimesh.util.concatenate((fixed, moving))
        proposal = source.copy()
        proposal.vertices[len(fixed.vertices):] += [.2, 0, 0]
        self.assertTrue(nonadjacent_crossings(source)['hits'])
        result, facts = restore_source_geometry(source, proposal)
        self.assertTrue(facts['used'], facts)
        self.assertLess(facts['retained_moving_vertices'], .1 * len(moving.vertices))
        self.assertLess(facts['max_corresponding_vertex_motion_mm'], .1)
        self.assertFalse(nonadjacent_crossings(result)['hits'])
        np.testing.assert_array_equal(result.faces, source.faces)
        np.testing.assert_array_equal(result.vertices[:len(fixed.vertices)], fixed.vertices.astype(np.float32))

