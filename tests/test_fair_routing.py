"""An admitted family cannot silently fall back after integrity failure."""
import unittest,tempfile
from pathlib import Path
from unittest.mock import patch
import trimesh
from recovery.general_smooth import reconstruct
from recovery.reconstruction import StrategyOptions

class FairRoutingTests(unittest.TestCase):
    def test_admitted_failure_cannot_enter_another_fitter(self):
        def fail(source,output,mesh,target,samples,progress):
            progress('fair_source_regions','admitted test fixture');raise ValueError('retained region failed')
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'fixture.stl';trimesh.creation.box([80,12,1]).export(source)
            with patch('recovery.general_smooth._layered_candidate',side_effect=fail),patch('recovery.convert._convert_primary') as other:
                with self.assertRaisesRegex(ValueError,'Admitted layered Smooth'):reconstruct(source,Path(folder)/'out.step',StrategyOptions())
                other.assert_not_called()


    def test_explicit_fair_failure_never_calls_substitute_or_serves_partial_step(self):
        from recovery.convert import convert_mesh
        from recovery.errors import AdmittedFairReconstructionError
        from converter_app.mesh_routes import step_export_allowed,download
        from fastapi import HTTPException
        def fail(source,output,mesh,target,samples,progress):
            progress('fair_source_regions','admitted independent fixture')
            output.write_text('partial rejected artifact')
            raise ValueError('positive section thickness failed')
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'fixture.stl';output=Path(folder)/'candidate.step'
            trimesh.creation.box([80,12,1]).export(source);original=source.read_bytes()
            for strategy in ('general_smooth',):
                output.unlink(missing_ok=True)
                with self.subTest(strategy=strategy),patch('recovery.general_smooth._layered_candidate',side_effect=fail),patch('recovery.conforming.recover_conforming') as conforming,patch('recovery.faceted.recover_faceted') as faceted:
                    with self.assertRaises(AdmittedFairReconstructionError):
                        convert_mesh(source,output,policy='analytic',strategy=strategy,samples=20)
                    conforming.assert_not_called();faceted.assert_not_called()
                self.assertEqual(source.read_bytes(),original)
                self.assertTrue(output.exists())  # Failed artifact existence must not grant export.
                job={'status':'failed','quality':None}
                self.assertFalse(step_export_allowed(job))
                with patch('converter_app.mesh_routes.jobs.get',return_value=job):
                    with self.assertRaises(HTTPException) as caught:download('a'*32,'step')
                    self.assertEqual(caught.exception.status_code,409)

    def test_nonadmitted_failure_keeps_existing_bounded_fallback(self):
        from recovery.convert import convert_mesh
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'fixture.stl';trimesh.creation.box([20,12,1]).export(source)
            with patch('recovery.convert._convert_primary',side_effect=ValueError('nonadmitted fit declined')),patch('recovery.conforming.recover_conforming',side_effect=ValueError('no generic segmentation')) as conforming,patch('recovery.faceted.recover_faceted',return_value={'acceptance':{'accepted':False},'total_seconds':0}) as faceted:
                q=convert_mesh(source,Path(folder)/'out.step',policy='analytic',samples=20)
                conforming.assert_called_once();faceted.assert_called_once()
                self.assertFalse(q['automatic_fallback']['used'])

if __name__=='__main__':unittest.main()

