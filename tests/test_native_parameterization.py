import unittest
from pathlib import Path
from recovery.occ_tools import read_step,edges_of,faces_of
from recovery.editability import edit_tools,apply_edit,reference_fillet,match_straight_edge,_rebuild_parameters_only_if_invalid
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRep import BRep_Tool
from OCP.BRepLib import BRepLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet

class NativeParameterizationTests(unittest.TestCase):
    def test_four_exact_valid_native_edits_retain_existing_parameterization(self):
        root=Path(__file__).parent/'fixtures'/'native_parameterization'
        reference=read_step(root/'reference.step');tools,_=edit_tools(reference)
        outputs=[]
        for name,kind,tool,_ in tools:
            result=apply_edit(read_step(root/'candidate.step'),tool,kind)
            self.assertTrue(BRepCheck_Analyzer(result).IsValid(),name)
            self.assertTrue(BRepCheck_Analyzer(result,True,False,True).IsValid(),name)
            outputs.append(result)
        _,points=reference_fillet(reference,.3);candidate=read_step(root/'candidate.step')
        operation=BRepFilletAPI_MakeFillet(candidate);operation.Add(.3,match_straight_edge(candidate,points));operation.Build()
        self.assertTrue(operation.IsDone());outputs.append(operation.Shape())
        for result in outputs:
            self.assertTrue(BRepCheck_Analyzer(result,True,False,True).IsValid())
            edges=edges_of(result);faces=faces_of(result)
            curves=[BRep_Tool.Curve_s(e,0.,0.) for e in edges]
            tolerances=[BRep_Tool.Tolerance_s(e) for e in edges+faces]
            self.assertFalse(_rebuild_parameters_only_if_invalid(result))
            self.assertEqual(tolerances,[BRep_Tool.Tolerance_s(e) for e in edges+faces])
            self.assertEqual(curves,[BRep_Tool.Curve_s(e,0.,0.) for e in edges])
        # Reproduce the old bug on a disposable fresh edit, proving sensitivity.
        fresh_tools,_=edit_tools(read_step(root/'reference.step'))
        broken=apply_edit(read_step(root/'candidate.step'),fresh_tools[0][2],'cut')
        BRepLib.SameParameter_s(broken,1e-9,True)
        self.assertFalse(BRepCheck_Analyzer(broken).IsValid())

if __name__=='__main__':unittest.main()
