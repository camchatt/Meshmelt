"""Real serialized smooth-dome geometry and app-contract regressions."""
import json,tempfile,unittest,hashlib
from pathlib import Path
import numpy as np,trimesh
from recovery.convert import convert_mesh
from recovery.smooth_dome import build,screen,seam_continuity
from recovery.occ_tools import read_step,faces_of,face_info
from recovery.topology_audit import step_audit
from recovery.reconstruction import validate_strategy,StrategyOptions,select_strategy
from converter_app.mesh_routes import ConversionRequest,step_export_allowed
from OCP.BRepAdaptor import BRepAdaptor_Surface
FIXTURE=Path(__file__).resolve().parent/'fixtures/mesh_recovery/irregular-dome.stl'

class SmoothDomeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();cls.folder=Path(cls.temp.name);cls.mesh=trimesh.load(FIXTURE,force='mesh',process=True);cls.original=hashlib.sha256(FIXTURE.read_bytes()).hexdigest();cls.results={}
        for name,height in [('baseline',None),('height24',24.0)]:
            opts={'max_deviation_mm':.4}
            if height:opts['dome_height_mm']=height
            p=cls.folder/(name+'.step');q=convert_mesh(FIXTURE,p,policy='analytic',strategy='smooth_dome',strategy_options=opts,samples=1000)
            cls.results[name]=(p,q)
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()
    def test_smooth_source_fit_and_raw_serialized_geometry(self):
        p,q=self.results['baseline'];self.assertTrue(q['acceptance']['accepted'],q['acceptance']);self.assertLess(q['fidelity']['step_surface_to_mesh']['max_mm'],.4)
        raw=read_step(p);self.assertEqual(len(faces_of(raw)),3);self.assertEqual(sum(face_info(f)['type']=='bspline' for f in faces_of(raw)),1)
        self.assertTrue(step_audit(p)['exact_curve_on_surface_valid']);self.assertTrue(seam_continuity(raw)['periodic_seam_G1_sampled'])
        self.assertFalse(q.get('automatic_fallback'));self.assertEqual(select_strategy(self.mesh,'auto')[0],'smooth_dome')
        # A single genuine higher-degree spline, rather than planar source patches.
        top=next(f for f in faces_of(raw) if face_info(f)['type']=='bspline');s=BRepAdaptor_Surface(top).BSpline();self.assertGreaterEqual(s.UDegree(),3);self.assertGreaterEqual(s.VDegree(),3)
    def test_real_height_regeneration_preserves_footprint_and_smooth_faces(self):
        _,base=self.results['baseline'];p,q=self.results['height24'];self.assertTrue(q['acceptance']['accepted'],q['acceptance'])
        bb=np.array(q['step_quality']['bbox_mm']);original=np.array(base['step_quality']['bbox_mm']);self.assertAlmostEqual(bb[1,2],24,delta=.001);np.testing.assert_allclose(bb[:,:2],original[:,:2],atol=.001)
        self.assertEqual(len(faces_of(read_step(p))),3);self.assertGreater(q['step_quality']['volume'],base['step_quality']['volume']*1.2)
        self.assertTrue(q['acceptance']['baseline_source_fit_within_target']);self.assertTrue(q['acceptance']['horizontal_footprint_preserved']);self.assertEqual(q['reconstruction']['fidelity_reference'],'height-adjusted source mesh')
        self.assertTrue(step_export_allowed({'status':'complete','quality':q}));self.assertEqual(hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),self.original)
    def test_rejects_unsupported_shapes_and_out_of_range_height(self):
        self.assertFalse(screen(trimesh.creation.icosphere())['supported']);opened=self.mesh.copy();opened.update_faces(np.arange(len(opened.faces))!=0);self.assertFalse(screen(opened)['supported'])
        with self.assertRaises(ValueError):build(self.mesh,100.0)
        for height in [0.,-1.,float('nan'),True]:
            with self.assertRaises(ValueError):StrategyOptions(dome_height_mm=height)
        with self.assertRaises(ValueError):validate_strategy('generic',{'dome_height_mm':24.0})
        with self.assertRaises(ValueError):validate_strategy('smooth_dome',None,'mesh')
    def test_api_contract_and_export_gate_require_checks(self):
        request=ConversionRequest(strategy='smooth_dome',strategy_options={'dome_height_mm':24.0,'max_deviation_mm':.4});self.assertEqual(request.strategy_options.dome_height_mm,24.0)
        _,q=self.results['height24'];bad=json.loads(json.dumps(q));bad['acceptance']['required_height_satisfied']=False;self.assertFalse(step_export_allowed({'status':'complete','quality':bad}))
        bad=json.loads(json.dumps(q));bad['acceptance']['exact_curve_on_surface_valid']=False;self.assertTrue(step_export_allowed({'status':'complete','policy':'analytic','quality':bad}));self.assertFalse(step_export_allowed({'status':'complete','policy':'mesh','quality':bad}))
if __name__=='__main__':unittest.main()
