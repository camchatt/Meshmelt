"""Pure request-origin policy tests for the standalone localhost server."""
import importlib.util,unittest
from pathlib import Path
from converter_app import desktop as module

class DesktopOriginTests(unittest.TestCase):
 def test_same_origin_and_native_local_requests(self):
  self.assertTrue(module.local_write_origin_allowed('http://127.0.0.1:12345','127.0.0.1:12345','same-origin'))
  self.assertTrue(module.local_write_origin_allowed(None,'localhost:12345',None))
 def test_cross_origin_rebinding_and_null_are_rejected(self):
  for origin,host,site in [('https://evil.example','127.0.0.1:12345','cross-site'),('http://127.0.0.1:1','127.0.0.1:2','same-site'),('null','127.0.0.1:12345',None),(None,'evil.example:12345',None),('http://user@127.0.0.1:12345','127.0.0.1:12345',None)]:
   self.assertFalse(module.local_write_origin_allowed(origin,host,site))

if __name__=='__main__':unittest.main()

class DesktopReuseTests(unittest.TestCase):
 def test_same_version_resets_before_reopening(self):
  import tempfile,json
  from unittest.mock import patch,MagicMock
  with tempfile.TemporaryDirectory() as tmp:
   data=Path(tmp);(data/'desktop-runtime.json').write_text(json.dumps({'url':'http://127.0.0.1:12345/#/mesh','port':12345,'pid':42}))
   def response(value):
    obj=MagicMock();obj.__enter__.return_value.read.return_value=value.encode();return obj
   with patch('urllib.request.urlopen',side_effect=[response(json.dumps({'pid':42,'version':module.VERSION})),response('window.meshToCadSession="test-token";'),response('{}')]) as call,patch.object(module.webbrowser,'open') as browser:
    self.assertTrue(module.reset_existing_instance(data,True))
   self.assertEqual(call.call_args.args[0].full_url,'http://127.0.0.1:12345/api/desktop/new-project');browser.assert_not_called()
 def test_untrusted_runtime_url_is_not_requested(self):
  import tempfile,json
  from unittest.mock import patch
  with tempfile.TemporaryDirectory() as tmp:
   data=Path(tmp);(data/'desktop-runtime.json').write_text(json.dumps({'url':'http://example.com:12345','port':12345,'pid':42}))
   with patch('urllib.request.urlopen') as call:self.assertFalse(module.reset_existing_instance(data,True))
   call.assert_not_called()

 def test_older_version_is_stopped_before_new_launch(self):
  import tempfile,json
  from unittest.mock import patch,MagicMock
  with tempfile.TemporaryDirectory() as tmp:
   data=Path(tmp);(data/'desktop-runtime.json').write_text(json.dumps({'url':'http://127.0.0.1:12345/#/mesh','port':12345,'pid':42}))
   def response(value):
    obj=MagicMock();obj.__enter__.return_value.read.return_value=value.encode();return obj
   with patch('urllib.request.urlopen',side_effect=[response(json.dumps({'pid':42,'version':'0.1.0-preview'})),response('window.meshToCadSession="test-token";'),response('{}'),OSError('closed')]) as call,patch.object(module.webbrowser,'open') as browser:
    self.assertFalse(module.reset_existing_instance(data,True))
   self.assertEqual(call.call_args_list[2].args[0].full_url,'http://127.0.0.1:12345/api/desktop/quit');browser.assert_not_called()
