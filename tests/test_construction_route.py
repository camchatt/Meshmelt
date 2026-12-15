"""Mesh-only construction transfer and non-regression routing checks."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import cadquery as cq
import trimesh
from recovery.validation import digest
from recovery.opening_refit.route import try_construction
from recovery.general_smooth import reconstruct
from recovery.reconstruction import StrategyOptions

class ConstructionRouteTests(unittest.TestCase):
    def test_mesh_only_auto_constructs_rounded_notch_and_preserves_upload(self):
        from recovery.convert import convert_mesh
        stock=cq.Workplane("XY").box(40,25,12,centered=(False,False,False)).edges().fillet(.6)
        tool=cq.Workplane("XY").box(8,10,16,centered=(False,False,False)).translate((8,-1,-2))
        solid=stock.cut(tool).val()
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/"unfamiliar.stl";output=Path(tmp)/"candidate.step"
            solid.exportStl(str(source),tolerance=.004,angularTolerance=.14,relative=False)
            mesh=trimesh.load(source,force="mesh");mesh.update_faces(mesh.nondegenerate_faces());mesh.remove_unreferenced_vertices();mesh.export(source)
            before=digest(source)
            q=convert_mesh(source,output,policy="analytic",strategy="auto",samples=1000,
                           strategy_options={"max_deviation_mm":.1},allow_fallback=False)
            self.assertEqual(q["strategy"],"construction_replay")
            self.assertTrue(q["download"]["allowed"])
            self.assertTrue(q["acceptance"]["exact_curve_on_surface_valid"])
            self.assertLess(sum(q["step_quality"]["surface_type_counts"].values()),50)
            self.assertEqual(before,digest(source))
            self.assertTrue(output.is_file())

    def test_unsupported_mesh_declines_without_artifacts(self):
        mesh=trimesh.creation.icosphere(subdivisions=2)
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/"source.stl";mesh.export(source);output=Path(tmp)/"candidate.step"
            before=digest(source)
            self.assertIsNone(try_construction(source,output,mesh,.1,100,lambda *a:None,None,before))
            self.assertFalse(output.exists());self.assertEqual(before,digest(source))

    def test_kill_switch_skips_search(self):
        with patch.dict(os.environ,{"MESHMELT_DISABLE_CONSTRUCTION":"1"}), patch("recovery.opening_refit.construction.convert",side_effect=AssertionError("search must not run")):
            self.assertIsNone(try_construction(None,None,None,.1,100,lambda *a:None,None,None))

    def test_explicit_general_strategy_does_not_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/"source.stl";trimesh.creation.box().export(source)
            with patch("recovery.opening_refit.route.try_construction",side_effect=AssertionError("search must not run")), patch("recovery.convert._convert_primary",side_effect=RuntimeError("existing route reached")):
                with self.assertRaisesRegex(RuntimeError,"existing route reached"):
                    reconstruct(source,Path(tmp)/"out.step",StrategyOptions())

    def test_admitted_fair_layered_route_keeps_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/"source.stl";trimesh.creation.box(extents=(50,8,2)).export(source)
            q={"acceptance":{"accepted":True},"step_quality":{"surface_type_counts":{"bspline":8}},"representation":{}}
            construction={"limitations":[]}
            with patch("recovery.general_smooth._layered_candidate",return_value=(q,construction,None)), patch("recovery.cad_export.classify",return_value={"allowed":True}), patch("recovery.opening_refit.route.try_construction",side_effect=AssertionError("must preserve layered priority")):
                result=reconstruct(source,Path(tmp)/"out.step",StrategyOptions(),construction_search=True)
            self.assertEqual(result["representation"]["classification"],"general_smooth_fair_regions")

    def test_specialist_selection_bypasses_general_search(self):
        from recovery.convert import _convert_primary
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/"source.stl";trimesh.creation.box().export(source)
            marker={"specialist":"preserved"}
            with patch("recovery.reconstruction.select_strategy",return_value=("smooth_primitives",{})), patch("recovery.reconstruction.reconstruct",return_value=marker) as specialist, patch("recovery.opening_refit.route.try_construction",side_effect=AssertionError("specialist must win")):
                self.assertIs(_convert_primary(source,Path(tmp)/"out.step",policy="analytic",strategy="auto"),marker)
                self.assertEqual(specialist.call_args.args[2],"smooth_primitives")

if __name__=="__main__":unittest.main()
