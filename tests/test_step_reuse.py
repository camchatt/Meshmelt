"""STEP artifact reuse preserves exact verified bytes and never promotes failed candidates."""
import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.TopAbs import TopAbs_FACE
from OCP.TopExp import TopExp_Explorer
from mesh2cad import brep


class StepReuseTests(unittest.TestCase):
    def run_build(self, mode):
        first=BRepPrimAPI_MakeBox(4.,5.,6.).Shape()
        second=BRepPrimAPI_MakeBox(7.,8.,9.).Shape()
        builder=object.__new__(brep.Builder);builder.report={}
        verified=[]
        def build():
            if mode=='none': return first
            if mode=='exception': raise RuntimeError('build failed')
            candidate=TopExp_Explorer(first,TopAbs_FACE).Current() if mode=='failed' else first
            ok=builder._roundtrip_ok(candidate)
            self.assertEqual(ok,mode!='failed')
            if ok: verified.append(builder._roundtrip_cache_path.read_bytes())
            return second if mode=='different' else first
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'candidate.step'
            with patch.object(builder,'build',side_effect=build), patch.object(brep,'write_step',wraps=brep.write_step) as writer:
                if mode=='exception':
                    with self.assertRaisesRegex(RuntimeError,'build failed'): builder.build_and_write(path)
                    self.assertFalse(path.exists())
                else:
                    shape=builder.build_and_write(path)
                    self.assertTrue(path.is_file())
                    if mode=='same': self.assertEqual(path.read_bytes(),verified[0])
                    if mode=='different': self.assertTrue(shape.IsEqual(second))
                    self.assertEqual(builder.report['serialized_step_reused'], mode=='same')
                    self.assertEqual(writer.call_count,1 if mode in ('same','none') else 2)
            self.assertEqual(list(Path(directory).glob('mesh2cad-step-*')),[])
            self.assertIsNone(builder._roundtrip_cache_path)
            self.assertIsNone(builder._roundtrip_cache_shape)

    def test_successful_roundtrip_reuses_exact_bytes(self): self.run_build('same')
    def test_cache_miss_writes_candidate(self): self.run_build('none')
    def test_different_shape_does_not_reuse(self): self.run_build('different')
    def test_failed_roundtrip_does_not_reuse(self): self.run_build('failed')
    def test_exception_cleans_temporary_artifact(self): self.run_build('exception')

if __name__=='__main__': unittest.main()
