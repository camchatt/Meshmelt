import unittest
from pathlib import Path
import tempfile
import trimesh
from recovery.mesh_learning import mesh_advice

class AdvisoryAbsenceTests(unittest.TestCase):
    def test_missing_optional_model_abstains_without_geometry_authority(self):
        with tempfile.TemporaryDirectory() as folder:
            result=mesh_advice(trimesh.creation.box(),Path(folder)/'absent.json')
        self.assertEqual(result,{'status':'not_trained','authority':'advisory only'})
        self.assertNotIn('accepted',result)
