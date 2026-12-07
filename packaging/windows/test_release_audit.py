import importlib.util,json,tempfile,unittest,zipfile,hashlib
from pathlib import Path
s=importlib.util.spec_from_file_location('release_audit',Path(__file__).with_name('audit_release.py'));a=importlib.util.module_from_spec(s);s.loader.exec_module(a)
class ReleaseAuditTests(unittest.TestCase):
 def test_public_source_and_attribution_are_allowed(self):
  self.assertIsNone(a.content_failure('recovery/public_source.py',b'# Spatial Lab methods by camchatt',{}))
  self.assertIsNone(a.content_failure('highs.pyd',b'_Z17highs_'+b'A'*40+b'__cxx',{}))
 def test_runtime_and_unapproved_models_are_rejected(self):
  self.assertIsNotNone(a.content_failure('mesh-jobs/123/candidate.step',b'private model',{}))
  self.assertIsNotNone(a.content_failure('.env',b'credential=value',{}))
  self.assertIsNotNone(a.content_failure('candidate.stl',b'private mesh',{}))
 def test_sample_hash_must_match(self):
  name='_internal/fixtures/mesh_recovery/Bolt_Test.stl';payload=b'published sample';approved={name:hashlib.sha256(payload).hexdigest()}
  self.assertIsNone(a.content_failure(name,payload,approved));self.assertIsNotNone(a.content_failure(name,b'changed sample',approved))
 def test_corresponding_source_hash_is_required(self):
  with tempfile.TemporaryDirectory()as d:
   path=Path(d)/'source.zip';payload=b'upstream source'
   with zipfile.ZipFile(path,'w')as z:z.writestr('sources/source.tar',payload);z.writestr('SOURCE-MANIFEST.json',json.dumps([{'file':'source.tar','sha256':hashlib.sha256(payload).hexdigest()}]))
   self.assertEqual(len(a.verify_sources(path)),1)
   with zipfile.ZipFile(path,'w')as z:z.writestr('sources/source.tar',b'wrong source');z.writestr('SOURCE-MANIFEST.json',json.dumps([{'file':'source.tar','sha256':hashlib.sha256(payload).hexdigest()}]))
   with self.assertRaisesRegex(ValueError,'checksum mismatch'):a.verify_sources(path)
if __name__=='__main__':unittest.main()
