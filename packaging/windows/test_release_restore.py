import importlib.util,json,tempfile,unittest,zipfile,hashlib
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('restore',Path(__file__).with_name('restore_release_materials.py'));r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)
class ReleaseRestoreTests(unittest.TestCase):
 def fixture(self,root,unsafe=False):
  (root/'docs/releases/0.1.10').mkdir(parents=True);(root/'packaging/windows').mkdir(parents=True);(root/'dist').mkdir()
  (root/'packaging/windows/requirements-build.lock.txt').write_bytes(b'pinned dependencies')
  (root/'packaging/windows/README-portable.txt').write_text('current README')
  (root/'dist/MeshToCAD.exe').write_bytes(b'fresh EXE');archive=root/'release.zip';source=b'corresponding source fixture'
  with zipfile.ZipFile(archive,'w')as z:
   z.writestr('MeshToCAD/MeshToCAD.exe',b'old EXE')
   z.writestr('MeshToCAD/licenses/../../outside.txt'if unsafe else'MeshToCAD/licenses/NOTICE',b'license fixture')
   z.writestr('MeshToCAD/third-party-sources/third-party-sources.zip',source)
  manifest={'artifacts':[{'filename':'portable-Windows.zip','sha256':r.digest(archive)},{'filename':'third-party-sources.zip','sha256':hashlib.sha256(source).hexdigest()}],'dependency_lock_sha256':{'packaging/windows/requirements-build.lock.txt':r.digest(root/'packaging/windows/requirements-build.lock.txt')}}
  (root/'docs/releases/0.1.10/release-manifest.json').write_text(json.dumps(manifest));return archive
 def test_restoration_preserves_fresh_executable(self):
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);archive=self.fixture(root)
   with patch.object(r,'ROOT',root):result=r.restore(archive,root/'dist')
   self.assertTrue(result['fresh_executable_preserved']);self.assertEqual((root/'dist/MeshToCAD.exe').read_bytes(),b'fresh EXE');self.assertTrue((root/'dist/licenses/NOTICE').is_file())
 def test_changed_dependencies_block_restore(self):
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);archive=self.fixture(root);(root/'packaging/windows/requirements-build.lock.txt').write_bytes(b'new dependencies')
   with patch.object(r,'ROOT',root):
    with self.assertRaisesRegex(ValueError,'lock changed'):r.restore(archive,root/'dist')
 def test_archive_path_traversal_is_rejected(self):
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);archive=self.fixture(root,True)
   with patch.object(r,'ROOT',root):
    with self.assertRaisesRegex(ValueError,'Unsafe'):r.restore(archive,root/'dist')
if __name__=='__main__':unittest.main()
