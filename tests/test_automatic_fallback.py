import copy,json,tempfile,unittest
from pathlib import Path
from contextlib import contextmanager
from unittest.mock import patch
import trimesh
from recovery.automatic_fallback import install
from recovery.validation import digest

class AutomaticFallbackTests(unittest.TestCase):
    def source(self,folder,extents=(2,2,2)):
        path=Path(folder)/'source.stl';trimesh.creation.box(extents=extents).export(path);return path

    def rejected(self,source,output,*args,**kwargs):
        output=Path(output);output.write_bytes(b'rejected smooth diagnostic')
        quality={'source':str(source),'acceptance':{'accepted':False,'exact_curve_on_surface_valid':False},
                 'strategy':'general_smooth','target_tolerance_mm':.1,'reconstruction':{'status':'rejected'}}
        output.with_suffix('.evaluation.json').write_text(json.dumps(quality))
        return quality

    def run_fallback(self,source,output,**kwargs):
        return install(self.rejected)(source,output,policy='analytic',strategy='auto',samples=100,**kwargs)

    def test_rejected_general_smooth_promotes_validated_planar_cad(self):
        with tempfile.TemporaryDirectory() as folder:
            source=self.source(folder);before=digest(source);output=Path(folder)/'candidate.step';runtime={'validated_shape':'stale'}
            q=self.run_fallback(source,output,runtime=runtime,original_profiles=source)
            self.assertTrue(q['acceptance']['accepted']);self.assertTrue(q['download']['allowed'])
            self.assertTrue(q['automatic_fallback']['used']);self.assertEqual(q['criteria_policy'],'faceted_source_fidelity')
            self.assertFalse(q['representation']['smooth_surfaces_recovered'])
            self.assertTrue(q['acceptance']['original_upload_fit_within_target'])
            self.assertNotEqual(runtime['validated_shape'],'stale');self.assertFalse(runtime['validated_shape'].IsNull())
            self.assertEqual((Path(folder)/'smooth-candidate.step').read_bytes(),b'rejected smooth diagnostic')
            self.assertEqual(digest(source),before);self.assertFalse(list(Path(folder).glob('fit-cache-*')))

    def test_construction_exception_including_admitted_method_failure_can_fallback(self):
        from recovery.errors import AdmittedFairReconstructionError
        def fail(*args,**kwargs):raise AdmittedFairReconstructionError('Smooth method cannot preserve its fair regions')
        with tempfile.TemporaryDirectory() as folder:
            source=self.source(folder);output=Path(folder)/'candidate.step'
            q=install(fail)(source,output,policy='analytic',strategy='auto',samples=100)
            self.assertTrue(q['acceptance']['accepted']);self.assertTrue(q['automatic_fallback']['used'])
            archived=json.loads((Path(folder)/'smooth-candidate.evaluation.json').read_text())
            self.assertEqual(archived['error']['type'],'AdmittedFairReconstructionError')

    def test_combined_rejected_exact_diagnostic_attempts_fallback_but_fit_only_does_not(self):
        from recovery.cad_export import PHYSICAL
        def report(source,output,*args,**kwargs):
            Path(output).write_bytes(b'smooth evidence')
            checks=dict.fromkeys(PHYSICAL,True)
            checks.update(accepted=False,sampled_fidelity_within_target=False,exact_curve_on_surface_valid=False)
            q={'acceptance':checks,'validation_policy':'analytic','criteria_policy':'general_smooth',
               'required_acceptance_checks':list(PHYSICAL)+['sampled_fidelity_within_target'],
               'target_tolerance_mm':.1,'fidelity':{'preserved':True}}
            Path(output).with_suffix('.evaluation.json').write_text(json.dumps(q));return q
        with tempfile.TemporaryDirectory() as folder:
            source=self.source(folder);output=Path(folder)/'candidate.step'
            q=install(report)(source,output,policy='analytic',samples=100)
            self.assertTrue(q['automatic_fallback']['used'])
            self.assertEqual((Path(folder)/'smooth-candidate.step').read_bytes(),b'smooth evidence')
            self.assertTrue(q['acceptance']['exact_curve_on_surface_valid'])
            def fit_only(*args,**kwargs):
                q=report(*args,**kwargs);q['acceptance']['exact_curve_on_surface_valid']=True;return q
            with patch('recovery.automatic_fallback.recover_automatic_faceted') as fallback:
                q=install(fit_only)(source,Path(folder)/'fit-only.step',policy='analytic',samples=100)
                fallback.assert_not_called();self.assertNotIn('automatic_fallback',q)

    def test_original_reference_fit_failure_never_promotes_candidate_or_shape(self):
        with tempfile.TemporaryDirectory() as folder:
            source=self.source(folder);original=Path(folder)/'original.stl';mesh=trimesh.creation.box();mesh.apply_translation((10,0,0));mesh.export(original)
            output=Path(folder)/'candidate.step';runtime={'validated_shape':'stale'}
            q=self.run_fallback(source,output,runtime=runtime,original_profiles=original)
            self.assertFalse(q['automatic_fallback']['used']);self.assertFalse(q['download']['allowed'])
            self.assertFalse(output.exists());self.assertEqual((Path(folder)/'unvalidated-candidate.step').read_bytes(),b'rejected smooth diagnostic');self.assertNotIn('validated_shape',runtime)
            candidate=json.loads((Path(folder)/'faceted-rejected-candidate.evaluation.json').read_text())
            self.assertFalse(candidate['acceptance']['original_upload_fit_within_target']);self.assertFalse(candidate['download']['allowed'])
            self.assertFalse(list(Path(folder).glob('fit-cache-*')))

    def test_reduced_candidate_must_pass_full_source_not_just_its_proxy(self):
        with tempfile.TemporaryDirectory() as folder:
            source=self.source(folder);wrong=Path(folder)/'wrong.stl';trimesh.creation.box().export(wrong)
            @contextmanager
            def reduced(*args,**kwargs):yield wrong,{'source_triangles':12,'fit_triangles':12,'validation_reference':'full-resolution working mesh'}
            output=Path(folder)/'candidate.step';runtime={}
            with patch('recovery.fit_mesh.fitting_mesh',reduced):
                q=self.run_fallback(source,output,runtime=runtime)
            self.assertFalse(q['automatic_fallback']['used']);self.assertNotIn('validated_shape',runtime)
            candidate=json.loads((Path(folder)/'faceted-rejected-candidate.evaluation.json').read_text())
            self.assertFalse(candidate['acceptance']['sampled_fidelity_within_target'])
            self.assertGreater(candidate['fidelity']['mesh_to_step_proxy']['max_mm'],.5)
            self.assertFalse(list(Path(folder).glob('fit-cache-*')))

    def test_source_preflight_rejection_blocks_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            source=self.source(folder);output=Path(folder)/'candidate.step'
            with patch('recovery.mesh_intersections.check_source_file',return_value={'passed':False,'message':'crossings remain'}),patch('recovery.faceted.recover_faceted') as build:
                q=self.run_fallback(source,output)
            build.assert_not_called();self.assertFalse(q['download']['allowed'])

    def test_explicit_intent_strategy_and_opt_out_are_not_replaced(self):
        for changes in ({'intent':{'explicit':'dimensioned'}},{'strategy':'smooth_primitives'},{'allow_fallback':False},{'policy':'faceted'}):
            called=[]
            def original(*args,**kwargs):called.append(kwargs);return {'sentinel':True}
            with patch('recovery.automatic_fallback.recover_automatic_faceted') as fallback:
                params={'policy':'analytic','strategy':'auto'};params.update(changes)
                self.assertEqual(install(original)('source','output',**params),{'sentinel':True})
                fallback.assert_not_called();self.assertEqual(len(called),1)

    def test_invalid_configuration_and_fatal_io_are_not_silently_replaced(self):
        with tempfile.TemporaryDirectory() as folder:
            source=self.source(folder);output=Path(folder)/'candidate.step';calls=[]
            def fail(*args,**kwargs):calls.append(1);raise OSError('disk full')
            with patch('recovery.automatic_fallback.recover_automatic_faceted') as fallback:
                with self.assertRaises(ValueError):install(fail)(source,output,tolerance=-1,policy='analytic')
                self.assertFalse(calls)
                runtime={'validated_shape':'stale'}
                with self.assertRaises(OSError):install(fail)(source,output,policy='analytic',runtime=runtime)
                self.assertNotIn('validated_shape',runtime);fallback.assert_not_called()
            self.assertFalse(list(Path(folder).glob('fit-cache-*')))

    def test_dense_input_reuses_smaller_validated_fit_copy_for_faceted_limit(self):
        from recovery.fit_mesh import fitting_mesh
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'dense.stl';mesh=trimesh.creation.box(extents=(2,2,2))
            for _ in range(7):mesh=mesh.subdivide()
            self.assertGreater(len(mesh.faces),50000);mesh.export(source);before=digest(source)
            output=Path(folder)/'candidate.step';reports=[]
            def smooth(source,output,*args,**kwargs):
                with fitting_mesh(source,mesh,output,64,lambda *args:None) as (path,report):reports.append(copy.deepcopy(report))
                return self.rejected(source,output,*args,**kwargs)
            # The desktop already performed this expensive full-source scan;
            # the remaining native CAD and full-source fidelity checks run here.
            with patch('recovery.mesh_intersections.check_source_file',return_value={'passed':True,'source_sha256':before}):
                q=install(smooth)(source,output,policy='analytic',samples=100,strategy='auto')
            self.assertTrue(q['acceptance']['accepted']);self.assertTrue(q['automatic_fallback']['used'])
            self.assertTrue(q['fit_mesh']['reused_validated_fit_mesh']);self.assertEqual(q['fit_mesh']['fit_sha256'],reports[0]['fit_sha256'])
            self.assertLessEqual(q['fit_mesh']['fit_triangles'],64)
            self.assertEqual(q['source_sha256'],before);self.assertGreater(q['source_health']['triangles'],50000)
            self.assertFalse(q['representation']['source_triangle_geometry_preserved'])
            self.assertFalse(list(Path(folder).glob('fit-cache-*')));self.assertFalse(list(Path(folder).glob('fit-mesh-*')))

    def test_default_original_reference_target_is_smooth_option_not_outer_tolerance(self):
        def fail(*args,**kwargs):raise RuntimeError('Smooth construction failed')
        with tempfile.TemporaryDirectory() as folder:
            source=self.source(folder);original=Path(folder)/'original.stl';trimesh.creation.box(extents=(2.04,2.04,2.04)).export(original)
            output=Path(folder)/'candidate.step'
            q=install(fail)(source,output,tolerance=.01,policy='analytic',samples=100,original_profiles=original)
            self.assertTrue(q['acceptance']['accepted']);self.assertEqual(q['target_tolerance_mm'],.1)
            self.assertGreater(q['original_upload_fidelity']['mesh_to_step_proxy']['max_mm'],.01)
            self.assertTrue(q['acceptance']['original_upload_fit_within_target'])

    def test_open_source_is_not_filled_or_promoted(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'open.stl';box=trimesh.creation.box();trimesh.Trimesh(box.vertices,box.faces[1:],process=False).export(source)
            before=digest(source);output=Path(folder)/'candidate.step';runtime={'validated_shape':'stale'}
            q=self.run_fallback(source,output,runtime=runtime)
            self.assertFalse(q['automatic_fallback']['used']);self.assertFalse(q['download']['allowed'])
            self.assertEqual(digest(source),before);self.assertNotIn('validated_shape',runtime)
            self.assertFalse(list(Path(folder).glob('fit-cache-*')))

    def test_failed_construction_and_fallback_archive_partial_step_without_exposing_it(self):
        def fail(source,output,*args,**kwargs):
            Path(output).write_bytes(b'unvalidated partial STEP');raise RuntimeError('construction failed')
        with tempfile.TemporaryDirectory() as folder:
            source=self.source(folder);output=Path(folder)/'candidate.step'
            with patch('recovery.mesh_intersections.check_source_file',return_value={'passed':False,'message':'blocked'}):
                q=install(fail)(source,output,policy='analytic',samples=100)
            self.assertFalse(q['download']['allowed']);self.assertFalse(output.exists())
            self.assertEqual((Path(folder)/'unvalidated-candidate.step').read_bytes(),b'unvalidated partial STEP')
            self.assertTrue((Path(folder)/'smooth-candidate.evaluation.json').is_file())

if __name__=='__main__':unittest.main()
