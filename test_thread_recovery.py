import math,tempfile,unittest
from pathlib import Path
import numpy as np
import trimesh
from pydantic import ValidationError
from recovery.thread_kernel import ThreadPlan,construct_thread,inspect_material
from recovery.thread_analysis import analyze_thread,fit_screw_symmetry,radial_sections
from recovery.occ_tools import faces_of


class ThreadRecoveryTests(unittest.TestCase):
    def test_intent_nonthread_is_explicit_unsupported_and_source_immutable(self):
        from recovery.bolt_recovery import reconstruct_intent
        import hashlib,json
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/'not-a-thread.stl';output=Path(tmp)/'candidate.step'
            trimesh.creation.cylinder(radius=8,height=34.8,sections=48).export(source)
            before=hashlib.sha256(source.read_bytes()).hexdigest()
            report=reconstruct_intent(source,output,.01,dict(thread_pitch_mm=1.5,head_diameter_mm=16,overall_length_mm=34.8))
            self.assertFalse(report['acceptance']['accepted']);self.assertEqual(report['reconstruction']['status'],'unsupported')
            self.assertFalse(output.exists());self.assertTrue(output.with_suffix('.evaluation.json').exists())
            self.assertEqual(before,hashlib.sha256(source.read_bytes()).hexdigest())

    def test_typed_plan_rejects_invalid_profiles_and_placement(self):
        base=dict(root_radius_mm=4,crest_radius_mm=5,pitch_mm=1.5,length_mm=9,root_width_mm=1.2,crest_width_mm=.15)
        for change in ({'pitch_mm':0},{'crest_radius_mm':3},{'root_width_mm':2},{'start_count':2},{'axis_direction':(1,0,0)},{'length_mm':float('nan')}):
            with self.assertRaises(ValidationError):ThreadPlan(**(base|change))

    def test_rings_and_random_nonperiodic_geometry_are_not_helices(self):
        z=np.linspace(0,15,1000);theta=np.arange(24)*2*np.pi/24
        rings=np.tile(4+.4*np.cos(2*np.pi*z/1.5),(24,1))
        result=fit_screw_symmetry(z,theta,rings)
        self.assertFalse(result['supported']);self.assertEqual(result['reason'],'repeating_rings_not_helix')
        noise=np.random.default_rng(611).normal(size=(24,len(z)))
        self.assertFalse(fit_screw_symmetry(z,theta,noise)['supported'])

    def test_known_native_thread_material_volume_pitch_hand_and_pose(self):
        from OCP.BRepMesh import BRepMesh_IncrementalMesh
        from OCP.StlAPI import StlAPI_Writer
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        for hand,transformed in [('right',False),('left',True)]:
            axis=np.array([1.,2.,3.]);axis/=np.linalg.norm(axis)
            radial=np.cross(axis,[0,0,1]);radial/=np.linalg.norm(radial)
            placement=dict(origin_mm=(7,-3,10),axis_direction=tuple(axis),radial_direction=tuple(radial),phase_radians=.37) if transformed else {}
            plan=ThreadPlan(root_radius_mm=4,crest_radius_mm=5,pitch_mm=1.5,length_mm=9,root_width_mm=1.2,crest_width_mm=.15,handedness=hand,**placement)
            shape,log=construct_thread(plan)
            props=GProp_GProps();BRepGProp.VolumeProperties_s(shape,props,1e-8)
            integral=.3*4**2+.15*5**2+2*.525*(4**2+4*5+5**2)/3
            oracle=math.pi*plan.length_mm/plan.pitch_mm*integral
            self.assertAlmostEqual(props.Mass()/oracle,1.,places=6)
            self.assertTrue(log['kernel_checks']['closed_solid']);self.assertLess(len(faces_of(shape)),25)
            from recovery.curve_consistency import curve_consistency
            audit=curve_consistency(shape)
            self.assertTrue(audit['all_checks_completed']);self.assertTrue(audit['within_numerical_bound'])
            self.assertGreater(audit['edge_uses_checked'],0)
            BRepMesh_IncrementalMesh(shape,.002,False,.06,False).Perform()
            with tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/'thread.stl';self.assertTrue(StlAPI_Writer().Write(shape,str(path)))
                report=analyze_thread(path);h=report['thread_hypothesis']
                self.assertTrue(h['supported']);self.assertEqual(h['handedness'],hand)
                self.assertAlmostEqual(h['pitch_mm'],1.5,delta=.006)
                self.assertAlmostEqual(h['root_radius_mm'],4,delta=.015)
                self.assertAlmostEqual(h['crest_radius_mm'],5,delta=.015)
                mesh=trimesh.load(str(path),force='mesh',process=True)
                origin=np.array(plan.origin_mm);a=np.array(plan.axis_direction);u=np.array(plan.radial_direction);v=np.cross(a,u)
                z,theta,r=radial_sections(mesh,origin,np.column_stack((u,v,a)),24,500)
                sign=1 if hand=='right' else -1
                d=(z[None,:]-sign*1.5*(theta[:,None]-plan.phase_radians)/(2*np.pi)+.75)%1.5-.75
                expected=4+np.clip((.6-abs(d))/.525,0,1)
                self.assertLess(np.max(abs(r-expected)),.012)

if __name__=='__main__':unittest.main()
