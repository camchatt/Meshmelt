"""Broad-phase coverage and diagnostic parity against exhaustive source-ID pairs."""
import unittest
import numpy as np
import trimesh
from recovery.mesh_intersections import nonadjacent_crossings


def controls():
    # Disconnected IDs include coplanar overlaps, edge/point contacts and zero-width bounds.
    triangles=np.array([[[0,0,0],[2,0,0],[0,2,0]], [[.2,.2,0],[1,.2,0],[.2,1,0]],
        [[2,0,0],[3,0,0],[2,1,0]], [[0,0,-1],[0,0,1],[1,1,0]],
        [[0,0,2],[2,0,2],[0,2,2]], [[0,0,0],[0,1,0],[0,0,1]]],dtype=float)
    return [trimesh.Trimesh(vertices=triangles.reshape(-1,3),faces=np.arange(triangles.size//3).reshape(-1,3),process=False),
        trimesh.creation.box(),trimesh.creation.icosphere(subdivisions=1),
        trimesh.creation.cylinder(radius=2,height=3,sections=24)]


class CellTreeCoverageTests(unittest.TestCase):
    def test_bounds_queries_include_every_exact_overlap(self):
        from vtkmodules.vtkCommonCore import vtkPoints,vtkIdList
        from vtkmodules.vtkCommonDataModel import vtkCellArray,vtkPolyData,vtkCellTreeLocator
        from vtkmodules.util.numpy_support import numpy_to_vtk,numpy_to_vtkIdTypeArray
        for mesh in controls():
            faces=np.asarray(mesh.faces,dtype=np.int64);tri=np.asarray(mesh.triangles)
            points=vtkPoints();points.SetData(numpy_to_vtk(np.asarray(mesh.vertices),deep=True))
            cells=vtkCellArray();cells.SetCells(len(faces),numpy_to_vtkIdTypeArray(np.column_stack((np.full(len(faces),3,dtype=np.int64),faces)).ravel(),deep=True))
            poly=vtkPolyData();poly.SetPoints(points);poly.SetPolys(cells)
            locator=vtkCellTreeLocator();locator.SetDataSet(poly);locator.BuildLocator()
            boxes=np.column_stack((tri.min(axis=1),tri.max(axis=1)))
            for bounds in boxes:
                ids=vtkIdList();locator.FindCellsWithinBounds(bounds[[0,3,1,4,2,5]],ids)
                actual={ids.GetId(k) for k in range(ids.GetNumberOfIds())}
                expected=set(np.flatnonzero(np.all(boxes[:,:3]<=bounds[3:],axis=1)&np.all(boxes[:,3:]>=bounds[:3],axis=1)))
                self.assertTrue(expected<=actual,(bounds,expected-actual))

    def test_exact_predicate_pair_parity_caps_and_immutable_inputs(self):
        import igl
        for mesh in controls():
            before_vertices=mesh.vertices.copy();before_faces=mesh.faces.copy();tri=np.asarray(mesh.triangles);boxes=np.column_stack((tri.min(axis=1),tri.max(axis=1)));expected=[];tested=0
            for i in range(len(tri)):
                for j in range(i+1,len(tri)):
                    if np.any(boxes[j,:3]>boxes[i,3:]) or np.any(boxes[j,3:]<boxes[i,:3]):continue
                    if np.any(mesh.faces[j,:,None]==mesh.faces[i][None,:]):continue
                    tested+=1;hit,coplanar,_,_=igl.tri_tri_intersection_test_3d(*(np.asarray(v).reshape(1,3) for v in [*tri[i],*tri[j]]))
                    if hit:expected.append(([i,j],bool(coplanar)))
            result=nonadjacent_crossings(mesh,max_hits=10000)
            self.assertEqual([(h['triangles'],h['coplanar']) for h in result['hits']],expected)
            self.assertEqual(result['tested_nonadjacent_bbox_pairs'],tested)
            self.assertTrue(result['exhausted_nonadjacent_pairs'])
            if expected:
                capped=nonadjacent_crossings(mesh,max_hits=1)
                self.assertEqual(capped['hits'][0],result['hits'][0]);self.assertFalse(capped['exhausted_nonadjacent_pairs'])
            np.testing.assert_array_equal(mesh.vertices,before_vertices);np.testing.assert_array_equal(mesh.faces,before_faces)
        with self.assertRaises(ValueError):nonadjacent_crossings(controls()[0],max_hits=0)

if __name__=='__main__':unittest.main()
