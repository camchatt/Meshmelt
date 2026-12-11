import math,unittest
import numpy as np
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert,BRepBuilderAPI_Transform
from OCP.gp import gp_Trsf,gp_Vec
from recovery.editability import _volume,_precise_bounds

class EditMeasurementTests(unittest.TestCase):
    def test_rational_cylinder_uses_accurate_mass_and_comparable_bounds(self):
        analytic=BRepPrimAPI_MakeCylinder(1.,10.).Shape()
        rational=BRepBuilderAPI_NurbsConvert(analytic,True).Shape()
        self.assertAlmostEqual(_volume(analytic),10*math.pi,places=7)
        self.assertAlmostEqual(_volume(rational),10*math.pi,places=7)
        self.assertLess(float(np.max(abs(_precise_bounds(analytic)-_precise_bounds(rational)))),1e-7)

    def test_real_dimension_change_is_still_measured(self):
        shape=BRepPrimAPI_MakeCylinder(1.,10.).Shape();move=gp_Trsf();move.SetTranslation(gp_Vec(.02,0,0))
        changed=BRepBuilderAPI_Transform(shape,move,True).Shape()
        self.assertGreater(float(np.max(abs(_precise_bounds(shape)-_precise_bounds(changed)))),.0199)

if __name__=='__main__':unittest.main()
