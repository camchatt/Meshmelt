"""Fit reduction must never replace the full-resolution acceptance reference."""
from pathlib import Path
import tempfile
import unittest
import trimesh
from recovery.fit_mesh import fitting_mesh
from recovery.validation import digest
from recovery.convert import _convert_primary


class DenseFitIntegration(unittest.TestCase):
    def test_proxy_is_bounded_ephemeral_and_source_is_immutable(self):
        mesh=trimesh.creation.box(extents=(7,5,3)).subdivide().subdivide()
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/'source.stl';mesh.export(source);before=digest(source)
            with fitting_mesh(source,mesh,Path(tmp)/'candidate.step',64,lambda *a:None) as (proxy,report):
                self.assertLessEqual(len(trimesh.load(proxy,force='mesh').faces),64)
                self.assertEqual(report['source_triangles'],len(mesh.faces))
                self.assertEqual(report['validation_reference'],'full-resolution working mesh')
                self.assertEqual(digest(source),before)
                self.assertTrue(proxy.is_file())
            self.assertFalse(proxy.exists());self.assertEqual(digest(source),before)

    def test_cad_is_measured_against_full_source_not_fit_proxy(self):
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/'full.stl';proxy=Path(tmp)/'fit.stl';output=Path(tmp)/'candidate.step'
            trimesh.creation.box(extents=(2,2,2)).export(source)
            trimesh.creation.box(extents=(1,1,1)).export(proxy)
            before=digest(source)
            q=_convert_primary(proxy,output,.1,'analytic',samples=100,strategy='generic',
                               _general_smooth=True,_validation_source=source)
            self.assertEqual(q['source_sha256'],before)
            self.assertAlmostEqual(q['source_health']['volume_mm3'],8)
            self.assertFalse(q['acceptance']['sampled_fidelity_within_target'])
            self.assertGreater(q['fidelity']['mesh_to_step_max_with_proxy_bound_mm'],.5)
            self.assertTrue(q['acceptance']['source_immutable'])

    def test_reference_override_cannot_bypass_specialist_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/'source.stl';trimesh.creation.box().export(source)
            with self.assertRaisesRegex(ValueError,'requires the general generic fitter'):
                _convert_primary(source,Path(tmp)/'out.step',policy='analytic',strategy='auto',
                                 _validation_source=source)


if __name__=='__main__':unittest.main()
