import json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
import trimesh
from recovery.mesh_repair import _indexed,inspect_mesh
from recovery.mesh_crossing_repair import (adjacent_crossings,boundary_retention,cap_fold_candidate,
    repair_crossings,validate_candidate,digest,_blender_path)
from recovery.mesh_intersections import nonadjacent_crossings,check_source_file,ALGORITHM_VERSION


def overlapping_boxes():
    first=trimesh.creation.box();second=trimesh.creation.box();second.apply_translation([.3,.2,.1])
    return trimesh.util.concatenate((first,second))


def folded_cup():
    count=24;vertices=[[0,0,0]];rings=[]
    profile=[(10.+.003*z*z,float(z)) for z in range(21)]+[(8.+.003*z*z,float(z)) for z in list(range(20,1,-1))+[.2,1.]]
    profile[-1]=(8.5,1.)
    for radius,z in profile:
        ids=[]
        for angle in np.arange(count)*2*np.pi/count:
            ids.append(len(vertices));vertices.append([radius*np.cos(angle),radius*np.sin(angle),z])
        rings.append(ids)
    end=len(vertices);vertices.append([0,0,1.]);faces=[]
    for j in range(count):faces.append([0,rings[0][(j+1)%count],rings[0][j]])
    for lower,upper in zip(rings[:-1],rings[1:]):
        for j in range(count):
            k=(j+1)%count;faces.extend(([lower[j],lower[k],upper[k]],[lower[j],upper[k],upper[j]]))
    for j in range(count):faces.append([rings[-1][j],rings[-1][(j+1)%count],end])
    return trimesh.Trimesh(vertices,faces,process=False)


class CrossingPredicateTests(unittest.TestCase):
    def test_shared_vertex_crossing_cannot_bypass_preflight(self):
        mesh=trimesh.Trimesh([[0,0,0],[2,0,0],[0,2,0],[1,1,1],[1,1,-1]],[[0,1,2],[0,3,4]],process=False)
        self.assertFalse(nonadjacent_crossings(mesh)['hits'])
        self.assertEqual(adjacent_crossings(mesh)['hit_count'],1)
        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory)/'source.stl';report=Path(directory)/'check.json';mesh.export(source)
            result=check_source_file(source,report);self.assertFalse(result['passed']);self.assertTrue(result['hits'])
            with patch('recovery.mesh_crossing_repair.adjacent_crossings',side_effect=AssertionError('cache missed')):
                self.assertEqual(check_source_file(source,report)['algorithm_version'],ALGORITHM_VERSION)

    def test_shared_edge_is_not_an_overlap(self):
        mesh=trimesh.Trimesh([[0,0,0],[2,0,0],[0,2,0],[0,-2,1e-7]],[[0,1,2],[1,0,3]],process=False)
        result=adjacent_crossings(mesh);self.assertFalse(result['hits']);self.assertTrue(result['exhausted_shared_vertex_pairs'])

    def test_coplanar_shared_vertex_area_overlap(self):
        mesh=trimesh.Trimesh([[0,0,0],[2,0,0],[0,2,0],[1,.2,0],[.2,1,0]],[[0,1,2],[0,3,4]],process=False)
        self.assertEqual(adjacent_crossings(mesh)['hit_count'],1)

    def test_loss_of_isolated_part_and_cavity_is_rejected(self):
        first=trimesh.creation.box(extents=[4,4,4]);second=trimesh.creation.box();second.apply_translation([8,0,0])
        source=trimesh.util.concatenate((first,second));self.assertFalse(boundary_retention(source,first)['passed'])
        cavity=trimesh.creation.box(extents=[2,2,2]);cavity.invert();hollow=trimesh.util.concatenate((first,cavity))
        self.assertFalse(boundary_retention(hollow,first)['passed'])
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'loss.stl';first.export(path)
            result=validate_candidate(source,path,'windows_native');self.assertFalse(result['accepted']);self.assertIn('boundary',result['reason'])

    def test_no_crossing_preserves_bytes_and_creates_no_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);source=folder/'source.stl';output=folder/'output.stl';trimesh.creation.icosphere(subdivisions=1).export(source);before=digest(source)
            result=repair_crossings(source,output,folder/'report.json',backends=[])
            self.assertEqual(result['status'],'not_needed');self.assertEqual(digest(source),before);self.assertFalse(output.exists())

    def test_rejected_engine_does_not_replace_source(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);source=folder/'source.stl';output=folder/'output.stl';overlapping_boxes().export(source);before=digest(source)
            invalid=trimesh.Trimesh([[0,0,0],[1,0,0],[0,1,0]],[[0,1,2]],process=False)
            with patch('recovery.mesh_crossing_repair.windows_native_candidate',return_value=(invalid,{'method':'test'})):
                result=repair_crossings(source,output,folder/'report.json',backends=['windows_native'])
            self.assertEqual(result['status'],'unresolved');self.assertFalse(output.exists());self.assertEqual(digest(source),before)

    def test_cyclic_fallback_is_geometry_based_and_keeps_connectivity(self):
        mesh=folded_cup();transform=trimesh.transformations.rotation_matrix(.47,[1,2,3]);transform[:3,3]=[30,-5,2];mesh.apply_transform(transform);mesh=_indexed(mesh)
        initial=nonadjacent_crossings(mesh,max_hits=20000);self.assertTrue(initial['hits'])
        candidate,evidence=cap_fold_candidate(mesh,initial)
        np.testing.assert_array_equal(candidate.faces,mesh.faces);self.assertTrue(inspect_mesh(candidate)['watertight'])
        self.assertFalse(nonadjacent_crossings(candidate,max_hits=20000)['hits']);self.assertFalse(adjacent_crossings(candidate)['hits'])
        self.assertTrue(evidence['outer_surface_preserved'])


class LocalEngineTests(unittest.TestCase):
    @unittest.skipUnless(os.name=='nt','Windows native API')
    def test_native_union_and_worker_import(self):
        from recovery.browser_worker import prepare_project
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);source=folder/'original.stl';overlapping_boxes().export(source);before=digest(source)
            info=prepare_project(folder);repair=json.loads((folder/'repair-report.json').read_text())
            self.assertEqual(repair['crossing_repair']['backend'],'windows_native');self.assertTrue(repair['crossing_repair']['changed'])
            self.assertTrue(info['surface_crossings']['passed']);self.assertEqual(digest(source),before)
            self.assertTrue((folder/'crossing-input.stl').exists());self.assertTrue((folder/'source-intersections.json').exists())

    @unittest.skipUnless(_blender_path(),'Optional Blender executable')
    def test_blender_union_unrelated_curved_solids(self):
        first=trimesh.creation.icosphere(subdivisions=1);second=trimesh.creation.box(extents=[1.5,1.5,1.5]);second.apply_translation([.6,.2,.1]);mesh=trimesh.util.concatenate((first,second))
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);mesh.export(folder/'source.stl')
            result=repair_crossings(folder/'source.stl',folder/'result.stl',folder/'report.json',backends=['blender_exact'])
            self.assertEqual(result['status'],'ready',result);self.assertTrue(result['validation']['boundary_retention']['passed'])


if __name__=='__main__':unittest.main()
