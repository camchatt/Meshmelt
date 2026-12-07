import unittest
import numpy as np
from recovery.validation import _stratified_indexes,reverse_parameters


class ValidationBudgetTests(unittest.TestCase):
    def test_small_faces_receive_samples_among_large_faces(self):
        labels=np.r_[np.zeros(100000,dtype=int),np.ones(7,dtype=int),np.full(100,2)]
        indexes=_stratified_indexes(labels,1000)
        self.assertEqual(len(indexes),1000);self.assertEqual(len(np.unique(indexes)),1000)
        self.assertEqual(set(labels[indexes]),{0,1,2})
        self.assertEqual(sum(labels[indexes]==1),7)
        np.testing.assert_array_equal(indexes,_stratified_indexes(labels,1000))

    def test_reverse_budget_limits_evaluations_and_retains_area_samples(self):
        uv=np.arange(2400,dtype=float).reshape(-1,2)
        faces=np.arange(1200).reshape(-1,3);labels=np.repeat(np.arange(4),100)
        vertex_faces=np.repeat(np.arange(4),300);random_uv=np.array([[.25,.75],[.4,.6]])
        points,ids,report=reverse_parameters(uv,faces,labels,vertex_faces,random_uv,np.array([1,3]),200)
        self.assertEqual(len(points),200);self.assertEqual(len(ids),200)
        np.testing.assert_array_equal(points[-2:],random_uv)
        self.assertEqual(report['faces_covered_by_vertices'],4)
        self.assertEqual(report['faces_covered_by_centroids'],4)
        self.assertEqual(report['available_points'],1602)
        self.assertIn('not a global deviation bound',report['limitation'])

    def test_default_full_sampling_and_insufficient_budget(self):
        uv=np.array([[0.,0],[1,0],[0,1]]);faces=np.array([[0,1,2]])
        points,ids,report=reverse_parameters(uv,faces,np.array([0]),np.zeros(3,int),np.array([[.2,.3]]),np.array([0]))
        np.testing.assert_array_equal(points,np.vstack([uv,[[1/3,1/3]],[[.2,.3]]]))
        self.assertEqual(len(points),5)
        with self.assertRaises(ValueError):_stratified_indexes(np.array([0,1]),1)
        with self.assertRaises(ValueError):reverse_parameters(uv,faces,np.array([0]),np.zeros(3,int),np.array([[.2,.3]]),np.array([0]),1)


if __name__=='__main__':unittest.main()
