import unittest
from pydantic import ValidationError
import trimesh
from recovery.reconstruction import StrategyOptions,select_strategy,validate_strategy
from converter_app.mesh_routes import step_export_allowed


class ReconstructionTests(unittest.TestCase):
    def test_explicit_step_uncertainty_is_per_writer_and_does_not_change_generic_default(self):
        import tempfile,re
        from pathlib import Path
        import cadquery as cq
        from OCP.Interface import Interface_Static
        from OCP.STEPControl import STEPControl_Writer
        from mesh2cad.brep import write_step
        STEPControl_Writer()
        before=(Interface_Static.IVal_s('write.precision.mode'),Interface_Static.RVal_s('write.precision.val'))
        shape=cq.Workplane('XY').box(1,1,1).val().wrapped
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'explicit.step';self.assertTrue(write_step(shape,str(path),tolerance=.05))
            match=re.search(r'UNCERTAINTY_MEASURE_WITH_UNIT\(LENGTH_MEASURE\(([^)]+)\)',path.read_text())
            self.assertIsNotNone(match);self.assertAlmostEqual(float(match.group(1)),.05)
            self.assertEqual(before,(Interface_Static.IVal_s('write.precision.mode'),Interface_Static.RVal_s('write.precision.val')))
            generic=Path(directory)/'generic.step';self.assertTrue(write_step(shape,str(generic)))
            match=re.search(r'UNCERTAINTY_MEASURE_WITH_UNIT\(LENGTH_MEASURE\(([^)]+)\)',generic.read_text())
            self.assertNotAlmostEqual(float(match.group(1)),.05)
            with self.assertRaises(ValueError):write_step(shape,str(path),tolerance=float('nan'))

    def test_collapsed_planar_proxy_is_bounded_and_bound_is_charged(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeFace
        from OCP.gp import gp_Pnt,gp_Pln,gp_Dir
        from recovery.surface_proxy import surface_proxy
        from recovery.validation import validate,distances
        from mesh2cad.brep import write_step
        import numpy as np
        import cadquery as cq
        for length,allowed in ((.0001,True),(1.,False)):
            a=gp_Pnt(0,0,0);b=gp_Pnt(length,0,0);wire=BRepBuilderAPI_MakeWire()
            wire.Add(BRepBuilderAPI_MakeEdge(a,b).Edge());wire.Add(BRepBuilderAPI_MakeEdge(b,a).Edge())
            face=BRepBuilderAPI_MakeFace(gp_Pln(a,gp_Dir(0,0,1)),wire.Wire(),True).Face()
            with patch('OCP.BRepMesh.BRepMesh_IncrementalMesh'):
                if allowed:
                    result=surface_proxy(face,.001)
                    self.assertEqual(result[-1][0]['proxy_error_bound_mm'],length)
                    distance,_,_=distances(np.array([[length/2,.0001,0]]),result[0],result[1])
                    self.assertTrue(np.isfinite(distance).all())
                else:
                    with self.assertRaisesRegex(ValueError,'omitted unsupported'):surface_proxy(face,.001)
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);mesh=root/'box.stl';step=root/'box.step'
            mesh.write_bytes(trimesh.creation.box().export(file_type='stl'))
            self.assertTrue(write_step(cq.Workplane('XY').box(1,1,1).val().wrapped,str(step)))
            def bounded(*args,**kwargs):
                result=list(surface_proxy(*args,**kwargs));result[-1]=[{'proxy_error_bound_mm':.02}];return tuple(result)
            with patch('recovery.validation.surface_proxy',side_effect=bounded):quality=validate(mesh,step,.01,samples=10)
            self.assertFalse(quality['acceptance']['sampled_fidelity_within_target'])
            self.assertGreater(quality['fidelity']['mesh_to_step_max_with_proxy_bound_mm'],.01)
            self.assertGreater(quality['fidelity']['step_to_mesh_max_with_proxy_bound_mm'],.01)

    def test_missing_planar_proxy_requires_three_straight_edges(self):
        from unittest.mock import patch
        from OCP.gp import gp_Pnt
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon,BRepBuilderAPI_MakeFace,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeEdge
        from OCP.GC import GC_MakeArcOfCircle
        from recovery.surface_proxy import surface_proxy
        polygon=BRepBuilderAPI_MakePolygon()
        for xyz in ((0,0,0),(1,0,0),(.5,1e-8,0)):polygon.Add(gp_Pnt(*xyz))
        polygon.Close();triangle=BRepBuilderAPI_MakeFace(polygon.Wire()).Face()
        a,b,c=gp_Pnt(0,0,0),gp_Pnt(1,0,0),gp_Pnt(0,1,0)
        arc=GC_MakeArcOfCircle(a,gp_Pnt(.5,-.2,0),b).Value()
        wire=BRepBuilderAPI_MakeWire()
        for edge in (BRepBuilderAPI_MakeEdge(arc).Edge(),BRepBuilderAPI_MakeEdge(b,c).Edge(),BRepBuilderAPI_MakeEdge(c,a).Edge()):wire.Add(edge)
        curved=BRepBuilderAPI_MakeFace(wire.Wire()).Face()
        with patch('OCP.BRepMesh.BRepMesh_IncrementalMesh'):
            v,f,_,_,_,_,missing=surface_proxy(triangle,.001)
            self.assertEqual(len(v),3);self.assertEqual(len(f),1)
            self.assertEqual(missing[0]['fallback'],'exact triangular planar BRep boundary')
            with self.assertRaisesRegex(ValueError,'omitted unsupported'):surface_proxy(curved,.001)

    def test_options_and_incompatible_contracts_fail_closed(self):
        for value in (0.,-1.,float('inf'),float('nan'),True):
            with self.subTest(value=value),self.assertRaises(ValidationError):
                StrategyOptions(max_deviation_mm=value)
        with self.assertRaises(ValidationError):StrategyOptions(unknown=True)
        with self.assertRaises(ValueError):validate_strategy('radial_shell',policy='mesh')
        with self.assertRaises(ValueError):validate_strategy('mechanical_joint',intent={})
        self.assertEqual(validate_strategy('auto',policy='mesh')[0],'generic')

    def test_unrelated_geometry_does_not_use_reference_joint_or_shell(self):
        for mesh in (trimesh.creation.box(),trimesh.creation.box(extents=(26,26,14.5))):
            self.assertEqual(select_strategy(mesh,'auto')[0],'general_smooth')
            with self.assertRaises(ValueError):select_strategy(mesh,'mechanical_joint')
            with self.assertRaises(ValueError):select_strategy(mesh,'radial_shell')

    def test_reconstruction_export_requires_every_declared_check(self):
        names=['valid_complete_solid','manifold_step_topology','manifold_source_topology',
            'source_topology_preserved','source_immutable','has_recovered_curved_faces',
            'sampled_fidelity_within_target','volume_change_within_reference_limit','reference_boundary_distance_within_target','exact_curve_on_surface_valid']
        checks={key:True for key in names};checks['accepted']=True
        quality={'criteria_policy':'smooth_reconstruction','reconstruction':{'strategy':'radial_shell','status':'ready'},
            'acceptance':checks,'required_acceptance_checks':names}
        job={'status':'complete','quality':quality}
        self.assertTrue(step_export_allowed(job))
        for name in names:
            checks[name]=False
            from recovery.cad_export import FIT_CHECKS
            # Fit targets and exact parameter diagnostics do not block Smooth.
            self.assertEqual(step_export_allowed(job),name in FIT_CHECKS or name=='exact_curve_on_surface_valid',name)
            checks[name]=True
        quality['required_acceptance_checks']=[]
        self.assertFalse(step_export_allowed(job))


if __name__=='__main__':unittest.main()
