"""Browser candidate curves must be true BRep trims, not display diagonals."""
import unittest,tempfile,json
from pathlib import Path
import numpy as np
from .browser_worker import candidate_preview

class BrowserCurveTests(unittest.TestCase):
    def test_cylinder_preview_contains_rim_curves_and_seam_not_mesh_diagonals(self):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
        from OCP.STEPControl import STEPControl_Writer,STEPControl_AsIs
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp);writer=STEPControl_Writer();writer.Transfer(BRepPrimAPI_MakeCylinder(5.,10.).Shape(),STEPControl_AsIs);writer.Write(str(folder/'candidate.step'))
            candidate_preview(folder)
            display=json.loads((folder/'candidate.display.json').read_text())
            self.assertEqual(display['edge_source'],'brep_curves')
            self.assertEqual(display['tessellation_deflection_mm'],.025)
            self.assertEqual(display['tessellation_angular_deflection_rad'],.3)
            points=np.asarray(display['positions']).reshape(-1,3)[:,[0,2,1]]
            mesh_triangles=points[np.asarray(display['indices']).reshape(-1,3)]
            for triangle in mesh_triangles:
                if np.ptp(triangle[:,2])<1e-7:continue
                # Preview-only angular coarsening must retain the 0.025 mm
                # chord target on known exact cylindrical geometry.
                for a,b in zip(triangle,np.roll(triangle,-1,axis=0)):
                    self.assertGreaterEqual(np.linalg.norm((a[:2]+b[:2])/2),5-.025-1e-7)
            segments=np.asarray(display['edge_positions']).reshape(-1,2,3)[:,:,[0,2,1]]
            self.assertGreater(len(segments),20)
            for a,b in segments:
                on_rim=abs(a[2]-b[2])<1e-7 and min(abs(a[2]),abs(a[2]-10))<1e-7
                on_seam=np.linalg.norm(a[:2]-b[:2])<1e-7
                self.assertTrue(on_rim or on_seam,'A cylinder face triangulation diagonal was incorrectly exported as a BRep edge')
                self.assertAlmostEqual(np.linalg.norm(a[:2]),5.,places=7)
                self.assertAlmostEqual(np.linalg.norm(b[:2]),5.,places=7)

if __name__=='__main__':unittest.main()
