import tempfile,unittest
from pathlib import Path
import trimesh
from recovery.automatic_fallback import install,install_desktop_default

class DesktopFallbackTests(unittest.TestCase):
    def core(self,mesh_path,step_path,tolerance=.01,policy='mesh',samples=20000,overwrite=False,
             progress=None,intent=None,runtime=None,strategy='auto',strategy_options=None,
             allow_fallback=True,*,original_profiles=None):
        return dict(policy=policy,strategy=strategy,intent=intent,allow_fallback=allow_fallback,
                    runtime=runtime,original_profiles=original_profiles,progress=progress)

    def test_frozen_desktop_four_positional_call_enables_default_smooth(self):
        runtime={};progress=lambda *args:None
        entry=install_desktop_default(self.core)
        result=entry('source','candidate',.01,'analytic',progress=progress,runtime=runtime,
                     strategy='auto',allow_fallback=False,original_profiles='original')
        self.assertTrue(result['allow_fallback']);self.assertIs(result['runtime'],runtime)
        self.assertIs(result['progress'],progress);self.assertEqual(result['original_profiles'],'original')
        self.assertFalse(self.core('source','candidate',policy='analytic',allow_fallback=False)['allow_fallback'])
        self.assertIs(install_desktop_default(entry),entry)

    def test_intent_specialized_strict_and_explicit_faceted_flags_are_preserved(self):
        entry=install_desktop_default(self.core)
        for changes in ({'intent':{'dimensioned':True}},{'strategy':'generic'},
                        {'strategy':'smooth_primitives'},{'policy':'mesh'},{'policy':'faceted'}):
            params={'policy':'analytic','strategy':'auto','allow_fallback':False};params.update(changes)
            with self.subTest(changes=changes):self.assertFalse(entry('source','candidate',**params)['allow_fallback'])

    def test_positional_flag_is_changed_only_for_desktop_default(self):
        entry=install_desktop_default(self.core)
        result=entry('source','candidate',.01,'analytic',100,False,None,None,None,'auto',None,False)
        self.assertTrue(result['allow_fallback'])
        result=entry('source','candidate',.01,'mesh',100,False,None,None,None,'auto',None,False)
        self.assertFalse(result['allow_fallback'])

    def test_real_core_fallback_is_reached_from_frozen_call_pattern(self):
        def rejected(mesh_path,step_path,tolerance=.01,policy='mesh',samples=20000,overwrite=False,
                     progress=None,intent=None,runtime=None,strategy='auto',strategy_options=None,
                     allow_fallback=True,*,original_profiles=None):
            return {'acceptance':{'accepted':False,'exact_curve_on_surface_valid':False},
                    'strategy':'general_smooth','target_tolerance_mm':.1}
        core=install(rejected);desktop=install_desktop_default(core)
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'source.stl';trimesh.creation.box().export(source)
            output=Path(folder)/'candidate.step';runtime={}
            q=desktop(source,output,.01,'analytic',samples=100,strategy='auto',runtime=runtime,allow_fallback=False)
            self.assertTrue(q['acceptance']['accepted']);self.assertTrue(q['automatic_fallback']['used'])
            self.assertTrue(output.is_file());self.assertFalse(runtime['validated_shape'].IsNull())
            direct=core(source,Path(folder)/'direct.step',policy='analytic',allow_fallback=False)
            self.assertNotIn('automatic_fallback',direct)

if __name__=='__main__':unittest.main()
