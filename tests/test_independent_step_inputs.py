import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BRep import BRep_Tool,BRep_Builder
from OCP.TopAbs import TopAbs_VERTEX
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Pnt
from mesh2cad.brep import write_step
from recovery.independent_step_inputs import IndependentStepInputs
from recovery.occ_tools import read_step
from recovery.editability import exercise_step,exercise_step_with_input_reuse

def vertex(shape):return TopoDS.Vertex_s(TopExp_Explorer(shape,TopAbs_VERTEX).Current())

class IndependentInputTests(unittest.TestCase):
 def test_binary_restores_are_independent_and_cleanup_owned(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);step=root/'input.step';write_step(BRepPrimAPI_MakeBox(4.,5.,6.).Shape(),str(step));original=step.read_bytes()
   with patch('recovery.independent_step_inputs.read_step',wraps=read_step) as importer:
    with IndependentStepInputs(root/'out') as reader:
     first=reader(step);p=BRep_Tool.Pnt_s(vertex(first));BRep_Builder().UpdateVertex(vertex(first),gp_Pnt(100.,100.,100.),1e-7)
     second=reader(step);self.assertLess(BRep_Tool.Pnt_s(vertex(second)).Distance(p),1e-12)
     third=reader(step);self.assertFalse(second.IsSame(third));self.assertEqual(importer.call_count,1)
     cache=reader.root
    self.assertFalse(cache.exists());self.assertEqual(step.read_bytes(),original)
 def test_modified_input_refused(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);step=root/'input.step';write_step(BRepPrimAPI_MakeBox(4.,5.,6.).Shape(),str(step))
   with IndependentStepInputs(root/'out') as reader:
    reader(step);step.write_bytes(step.read_bytes()+b'\n')
    with self.assertRaisesRegex(RuntimeError,'Input STEP changed'):reader(step)
 def test_modified_snapshot_refused(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);step=root/'input.step';write_step(BRepPrimAPI_MakeBox(4.,5.,6.).Shape(),str(step))
   with IndependentStepInputs(root/'out') as reader:
    reader(step);snapshot=next(reader.root.glob('*.binbrep'));snapshot.write_bytes(snapshot.read_bytes()+b'x')
    with self.assertRaisesRegex(RuntimeError,'snapshot changed'):reader(step)
 def test_same_four_edit_decisions_and_measurements(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);step=root/'input.step';write_step(BRepPrimAPI_MakeBox(8.,9.,10.).Shape(),str(step))
   ordinary=exercise_step(step,root/'ordinary',step);reused=exercise_step_with_input_reuse(step,root/'reused',step)
   for first,second in zip(ordinary['operations'],reused['operations']):
    a={k:v for k,v in first.items() if k not in ('seconds','step','serialization')};b={k:v for k,v in second.items() if k not in ('seconds','step','serialization')}
    self.assertEqual(a,b)
   self.assertEqual(reused['input_import_reuse']['step_imports'],1);self.assertGreater(reused['input_import_reuse']['independent_binary_restores'],0)
   self.assertTrue(all(x['passed'] for x in reused['operations']))
if __name__=='__main__':unittest.main()
