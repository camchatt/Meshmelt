import tempfile
import unittest
import json
import math
from pathlib import Path

import trimesh
from scripts.mechanical_benchmarks import generate


class MechanicalFixtureTests(unittest.TestCase):
    def test_known_solid_and_open_control_preserve_reference(self):
        cases = {'cases': [
            {'id': 'closed', 'fixture': 'block_through_hole'},
            {'id': 'open', 'fixture': 'block_through_hole', 'remove_first_triangle': True},
        ]}
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            # Authored local fixture: its exact dimensions and volume are known;
            # the standalone repository does not require Spatial Lab's fixtures.
            import cadquery as cq
            from mesh2cad.brep import write_step
            reference = folder / 'reference';reference.mkdir()
            shape = cq.Workplane('XY').box(40,30,6).faces('>Z').workplane().hole(10).val()
            self.assertTrue(write_step(shape.wrapped,str(reference/'block_through_hole.step')))
            (reference/'ground_truth_manifest.json').write_text(json.dumps({'fixtures':{
                'block_through_hole':{'bbox_size_mm':[40,30,6],'volume_mm3':40*30*6-math.pi*5**2*6}}}))
            records = generate(folder, reference, cases)
            closed = trimesh.load(folder / 'closed/source.stl', force='mesh', process=True)
            opened = trimesh.load(folder / 'open/source.stl', force='mesh', process=True)
            self.assertTrue(closed.is_watertight)
            self.assertFalse(opened.is_watertight)
            self.assertEqual(len(opened.faces), len(closed.faces) - 1)
            self.assertTrue(all(record['reference_unchanged'] for record in records))
            self.assertEqual(records[0]['reference_sha256'], records[1]['reference_sha256'])
            self.assertAlmostEqual(closed.volume / records[0]['expected_volume_mm3'], 1, places=4)


if __name__ == '__main__':
    unittest.main()
