"""Parametric acceptance tests for the general converter (isolated converter env)."""
import unittest,tempfile,json
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import trimesh
from .convert import retain_mesh_tolerance,convert_mesh
from mesh2cad.segment import Region
from mesh2cad.fit import Cylinder


def cylinder_band(facets,radius=10.,height=3.):
    angle=np.arange(facets)*2*np.pi/facets
    vertices=np.r_[np.c_[radius*np.cos(angle),radius*np.sin(angle),np.zeros(facets)],
                   np.c_[radius*np.cos(angle),radius*np.sin(angle),np.full(facets,height)]]
    triangles=[];pverts=[];ptris=[]
    for i in range(facets):
        j=(i+1)%facets;triangles.extend([[i,j,j+facets],[i,j+facets,i+facets]])
        pverts.append(np.array([i,j,i+facets,j+facets]));ptris.append(np.array([2*i,2*i+1]))
    mesh=trimesh.Trimesh(vertices,np.array(triangles),process=False)
    seg=SimpleNamespace(m=mesh,V=vertices,pverts=pverts,ptris=ptris,pnormal=mesh.face_normals[::2])
    region=Region('cylinder',Cylinder([0,0,0],[0,0,1],radius),set(range(facets)))
    region.tris=np.arange(2*facets)
    return seg,region


class ConverterTests(unittest.TestCase):
    def test_chord_accuracy_policy_preserves_or_demotes_known_cylinder(self):
        for facets,expected_demote in [(16,True),(128,False)]:
            seg,region=cylinder_band(facets)
            sag=10*(1-np.cos(np.pi/facets))
            self.assertEqual(sag>.0095,expected_demote)
            regions,demotions=retain_mesh_tolerance(seg,[region],.01)
            self.assertEqual(bool(demotions),expected_demote)
            if expected_demote:
                covered=np.concatenate([r.tris for r in regions])
                np.testing.assert_array_equal(np.sort(covered),np.arange(2*facets))
                self.assertEqual(len(set(covered)),len(covered))
                self.assertTrue(all(r.kind=='plane' for r in regions))
                for r in regions:self.assertLess(np.max(abs(r.prim.dist(seg.V[seg.pverts[next(iter(r.patches))]]))),1e-10)
                self.assertAlmostEqual(demotions[0]['pre_demotion_surface_sample_max_mm'],sag,places=10)
            else:self.assertIs(regions[0],region)

    def test_plate_hole_end_to_end_analytic_and_source_immutable(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox,BRepPrimAPI_MakeCylinder
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.gp import gp_Pnt,gp_Dir,gp_Ax2
        from OCP.BRepMesh import BRepMesh_IncrementalMesh
        from OCP.StlAPI import StlAPI_Writer
        with tempfile.TemporaryDirectory() as temporary:
            folder=Path(temporary);source=folder/'plate.stl';output=folder/'plate.step'
            box=BRepPrimAPI_MakeBox(40.,30.,6.).Shape()
            cylinder=BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(20.,15.,-1.),gp_Dir(0,0,1)),5.,8.).Shape()
            solid=BRepAlgoAPI_Cut(box,cylinder).Shape();BRepMesh_IncrementalMesh(solid,.001,False,.1,True)
            StlAPI_Writer().Write(solid,str(source))
            from . import validation
            from mesh2cad.__main__ import verify_step
            before=source.read_bytes()
            with patch.object(validation,'read_step',wraps=validation.read_step) as read, \
                 patch.object(validation,'solid_checks',wraps=validation.solid_checks) as checks:
                quality=convert_mesh(source,output,samples=500)
            self.assertEqual(read.call_count,1)
            self.assertEqual(checks.call_count,1)
            raw=json.loads(output.with_suffix('.construction.json').read_text())
            # Keep the old report fields equivalent to upstream's independent verifier.
            for key,value in verify_step(output).items():self.assertEqual(raw[key],value)

            self.assertTrue(quality['acceptance']['accepted'])
            self.assertEqual(quality['step_quality']['surface_type_counts'],{'plane':6,'cylinder':1})
            self.assertEqual(quality['step_quality']['solids'],1)
            self.assertEqual(quality['step_quality']['brep_closed_orientable_genus'],1)
            self.assertEqual(source.read_bytes(),before)
            with self.assertRaises(FileExistsError):convert_mesh(source,output,samples=50)
            with self.assertRaises(ValueError):convert_mesh(source,source,samples=50)

    def test_planar_solid_is_accepted_as_planar_after_single_roundtrip(self):
        from . import validation
        with tempfile.TemporaryDirectory() as temporary:
            source=Path(temporary)/'box.stl';output=Path(temporary)/'box.step'
            source.write_bytes(trimesh.creation.box().export(file_type='stl'))
            before=source.read_bytes()
            with patch.object(validation,'read_step',wraps=validation.read_step) as read:
                quality=convert_mesh(source,output,samples=100)
            self.assertEqual(read.call_count,1)
            self.assertTrue(quality['acceptance']['valid_complete_solid'])
            self.assertFalse(quality['acceptance']['has_recovered_curved_faces'])
            self.assertTrue(quality['acceptance']['accepted'])
            self.assertEqual(quality['criteria_policy'],'planar_source_fidelity')
            self.assertEqual(quality['step_quality']['surface_type_counts'],{'plane':6})
            self.assertEqual(source.read_bytes(),before)


if __name__=='__main__':unittest.main()
