"""Source-only coupled carriers must remain exact, useful and bounded."""
import hashlib,json,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
import numpy as np
import trimesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
from OCP.gp import gp_Ax2,gp_Pnt,gp_Dir
from mesh2cad.segment import Segmenter
from mesh2cad.brep import write_step
from recovery.occ_tools import tessellate
from recovery.conforming import Budgets,UnsupportedConforming,radial_interval,feasible_radius,build_candidate,recover_conforming
from recovery.editability import match_straight_edge
from recovery.validation import validate
from recovery.topology_audit import step_audit


def source_corner():
    outer=BRepPrimAPI_MakeCylinder(10.,5.).Shape()
    cutter=BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(8.,0.,-1.),gp_Dir(0.,0.,1.)),6.,7.).Shape()
    shape=BRepAlgoAPI_Cut(outer,cutter).Shape();vertices,faces,_=tessellate(shape,.002,.1)
    return trimesh.Trimesh(vertices,faces,process=True)


class ConformingTests(unittest.TestCase):
    def test_continuous_radial_interval_includes_chord_interior_and_axis(self):
        angle=.2;tri=np.array([[[np.cos(angle),np.sin(angle),0.],[np.cos(angle),-np.sin(angle),0.],[np.cos(angle),np.sin(angle),1.]]])
        low,high=radial_interval(tri,[0,0,0],[0,0,1]);self.assertAlmostEqual(low,np.cos(angle));self.assertAlmostEqual(high,1.)
        degenerate=np.array([[[1.,0.,0.],[2.,0.,1.],[3.,0.,0.]]]);self.assertEqual(radial_interval(degenerate,[0,0,0],[0,0,1])[0],1.)
        tri=np.array([[[-1.,-1.,0.],[1.,-1.,0.],[0.,1.,1.]]]);self.assertEqual(radial_interval(tri,[0,0,0],[0,0,1])[0],0.)

    def test_radius_allocation_is_closest_feasible_not_unnecessary_minimax(self):
        radius,report=feasible_radius(10.,9.99,10.,.0085)
        self.assertAlmostEqual(radius,9.9985);self.assertLessEqual(report['continuous_carrier_max_mm'],.0085+1e-12)
        self.assertGreater(radius,9.995)
        with self.assertRaises(UnsupportedConforming):feasible_radius(10.,9.9,10.,.01)
        for bad in (float('nan'),float('inf'),0.,-1.):
            with self.assertRaises(ValueError):Budgets.from_target(bad)
        with self.assertRaises(ValueError):feasible_radius(10.,float('nan'),10.,.01)

    def test_true_joint_corner_source_fidelity_immutability_and_fixed_fillet(self):
        mesh=source_corner();before=hashlib.sha256(mesh.vertices.tobytes()+mesh.faces.tobytes()).hexdigest()
        regions=Segmenter(mesh).run();shape,report=build_candidate(mesh,regions,.01)
        self.assertTrue(BRepCheck_Analyzer(shape,True,False,True).IsValid())
        self.assertGreaterEqual(report['selected_surface_counts']['cylinder'],2)
        self.assertTrue(report['shared_intersections']);self.assertLess(max(r['physical_support_max_mm'] for r in report['shared_intersections']),1e-7)
        self.assertEqual(hashlib.sha256(mesh.vertices.tobytes()+mesh.faces.tobytes()).hexdigest(),before)
        edge=match_straight_edge(shape,np.array([[8.,6.,0.],[8.,6.,5.]]));operation=BRepFilletAPI_MakeFillet(shape);operation.Add(.3,edge);operation.Build()
        self.assertTrue(operation.IsDone());self.assertTrue(BRepCheck_Analyzer(operation.Shape(),True,False,True).IsValid())
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=root/'arbitrary-renamed-input.stl';output=root/'candidate.step';mesh.export(source);raw=source.read_bytes();self.assertTrue(write_step(shape,output,tolerance=1e-7))
            quality=validate(source,output,.01,500);audit=step_audit(output)
            self.assertTrue(quality['acceptance']['sampled_fidelity_within_target']);self.assertTrue(audit['exact_curve_on_surface_valid']);self.assertEqual(audit['free_boundary_edges'],0);self.assertEqual(source.read_bytes(),raw)
            app_quality=recover_conforming(source,root/'accepted.step',.01,100,context={'generic':True,'source_sha256':hashlib.sha256(raw).hexdigest(),'tolerance':.01,'mesh':mesh,'regions':regions})
            self.assertTrue(app_quality['acceptance']['accepted']);self.assertTrue(all(type(v) is bool for v in app_quality['acceptance'].values()));json.dumps(app_quality['acceptance'],allow_nan=False)

    def test_rotated_source_uses_intrinsic_axis(self):
        mesh=source_corner();matrix=trimesh.transformations.rotation_matrix(.61,[1.,2.,3.]);mesh.apply_transform(matrix)
        original=mesh.vertices.copy();shape,report=build_candidate(mesh,Segmenter(mesh).run(),.01)
        self.assertTrue(BRepCheck_Analyzer(shape,True,False,True).IsValid());self.assertGreaterEqual(report['selected_surface_counts']['cylinder'],2);np.testing.assert_array_equal(mesh.vertices,original)
        points=trimesh.transform_points(np.array([[8.,6.,0.],[8.,6.,5.]]),matrix);edge=match_straight_edge(shape,points);operation=BRepFilletAPI_MakeFillet(shape);operation.Add(.3,edge);operation.Build();self.assertTrue(operation.IsDone())

    def test_accepted_conforming_attempt_precedes_facets_and_preserves_archive(self):
        from recovery.convert import convert_mesh
        marker=object();runtime={'validated_shape':object()}
        def conforming(source,output,tolerance,count,progress,state,context):
            self.assertNotIn('validated_shape',state)
            for suffix in ('.step','.construction.json','.evaluation.json'):
                output.with_suffix(suffix).write_text('accepted strategy artifact')
            state['validated_shape']=marker
            return {'acceptance':dict.fromkeys(('accepted','valid_complete_solid','sampled_fidelity_within_target','manifold_step_topology','manifold_source_topology','source_topology_preserved','source_immutable','exact_curve_on_surface_valid'),True),'representation':{'classification':'mixed_analytic_and_source_conforming_patches'},'total_seconds':1.}
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=root/'renamed.stl';trimesh.creation.box().export(source);output=root/'candidate.step'
            rejected={'acceptance':{'accepted':False},'representation':{'classification':'reconstruction_failed'}}
            with patch('recovery.convert._convert_primary',return_value=rejected),patch('recovery.conforming.recover_conforming',side_effect=conforming),patch('recovery.faceted.recover_faceted') as faceted:
                result=convert_mesh(source,output,policy='analytic',runtime=runtime)
            faceted.assert_not_called();self.assertTrue(result['acceptance']['accepted']);self.assertIs(runtime['validated_shape'],marker)
            self.assertEqual(output.read_text(),'accepted strategy artifact');self.assertTrue((root/'conforming-candidate.step').exists())
            archived=json.loads((root/'smooth-candidate.evaluation.json').read_text());self.assertFalse(archived['acceptance']['accepted'])

    def test_ambiguous_intersection_is_preserved_by_declining_strategy(self):
        from mesh2cad.intersections import _intersection_branches
        mesh=source_corner();regions=Segmenter(mesh).run()
        with patch('mesh2cad.intersections._intersection_branches',side_effect=lambda a,b:_intersection_branches(a,b)*2):
            with self.assertRaisesRegex(UnsupportedConforming,'coupled cylinder pair'):build_candidate(mesh,regions,.01)

    def test_unsupported_multishell_and_stale_job_context_decline(self):
        first=trimesh.creation.box();second=first.copy();second.apply_translation([4,0,0]);mesh=trimesh.util.concatenate([first,second])
        with self.assertRaisesRegex(UnsupportedConforming,'one consistently oriented'):build_candidate(mesh,[],.01)
        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory)/'source.stl';first.export(source);output=Path(directory)/'out.step'
            with self.assertRaisesRegex(UnsupportedConforming,'job-local'):recover_conforming(source,output,.01,100,context={'generic':True,'source_sha256':'stale','tolerance':.01})
            self.assertFalse(output.exists())

if __name__=='__main__':unittest.main()
