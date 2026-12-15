"""End-to-end tests using independently cut solids, axis changes and blind features."""
import unittest
import numpy as np
import trimesh
import cadquery as cq
from recovery.occ_tools import tessellate
from recovery.opening_refit.wall_bore import detect
from recovery.opening_refit import construction as fit


def as_mesh(solid):
    v,f,_=tessellate(solid.wrapped,.003,.13)
    # OCCT includes collapsed triangles at the poles of the sphere patches.
    m=trimesh.Trimesh(v,f,process=True)
    m.update_faces(m.nondegenerate_faces())
    m.remove_unreferenced_vertices()
    assert m.is_volume
    return m


def corner(count=1,typ='through'):
    block=cq.Solid.makeBox(40,24,10)
    body=block.fillet(2.5,block.Edges())
    for xy in [(3.1,8),(36.9,16)][:count]:
        tool=cq.Solid.makeCylinder(2.0,14,(*xy,2 if typ=='blind' else -2))
        body=body.cut(tool)
    return body


class WallBore(unittest.TestCase):
    def test_clearance_and_direction(self):
        for n in (1,2):
            for i in range(3):
                m=as_mesh(corner(n))
                m.vertices=np.roll(m.vertices,i-2,axis=1)+[30,-12,1]
                through=[q for q in detect(m,i) if q['through']]
                self.assertEqual(len(through),n)
                for q in through:self.assertAlmostEqual(q['radius'],2.,places=4)
        self.assertFalse(any(q['through'] for q in detect(as_mesh(corner(typ='blind')))))
        boss=cq.Solid.makeCylinder(2.,10)
        self.assertEqual(detect(as_mesh(boss)),[])

    def test_step_is_not_a_large_drill(self):
        body=cq.Solid.makeBox(38,22,9)
        body=body.cut(cq.Solid.makeCylinder(1.99,15,(6,6,-1)))
        body=body.cut(cq.Solid.makeCylinder(2.,5,(6,6,6)))
        q=detect(as_mesh(body))
        self.assertEqual(sorted((round(b['radius'],3),b['through']) for b in q),
                         [(1.99,True),(2.,False)])

    def test_replay(self):
        for count in (1,2):
            m=as_mesh(corner(count))
            m.apply_transform(trimesh.transformations.rotation_matrix(.465,[1.,2.,-3.]))
            spec,orders=fit.infer(m)
            if count==2:
                self.assertEqual(spec.get('bore_evidence'),'inward_cylinder_walls')
            else:
                # The pre-existing fitter can recover this from the partial rim.
                self.assertIn('bore',spec)
            s,report=fit.search(m,.1)
            self.assertEqual(report['selected'],'round_then_cut')
            self.assertEqual(len(s.Faces()),26+count)
            self.assertTrue(s.isValid())

    def test_existing_route(self):
        base=cq.Solid.makeBox(40,24,10)
        old=base.fillet(2.5,base.Edges()).cut(cq.Solid.makeCylinder(2.,14,(10,8,-2)))
        spec,_=fit.infer(as_mesh(old))
        self.assertIn('bore',spec)
        self.assertNotIn('bore_evidence',spec)


if __name__=='__main__':unittest.main()
