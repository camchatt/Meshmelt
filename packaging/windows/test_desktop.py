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

import tempfile, json, io
from unittest.mock import patch, MagicMock


class DesktopReuseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.info = dict(port=12345, pid=42, url='http://127.0.0.1:12345/#/mesh')
        self.runtime = self.data/'desktop-runtime.json'
        self.runtime.write_text(json.dumps(self.info))

    def response(self, **values):
        status = dict(standalone=True, version=module.VERSION, pid=42)
        status.update(values)
        return io.BytesIO(json.dumps(status).encode())

    def test_reopen_only_reads_status(self):
        with patch('urllib.request.urlopen', return_value=self.response()) as call, patch.object(module.webbrowser,'open',return_value=True) as browser:
            self.assertTrue(module.reopen(self.data,False))
            call.assert_called_once_with('http://127.0.0.1:12345/api/desktop/status', timeout=.6)
            browser.assert_called_once_with(self.info['url'])

    def test_untrusted_runtime_url_is_not_requested(self):
        self.info['url']='http://example.com:12345'
        self.runtime.write_text(json.dumps(self.info))
        with patch('urllib.request.urlopen') as call:
            self.assertFalse(module.reopen(self.data,True))
            call.assert_not_called()

    def test_older_version_is_never_stopped(self):
        with patch('urllib.request.urlopen',return_value=self.response(version='rc23')) as call:
            with self.assertRaisesRegex(RuntimeError,'Quit app'):
                module.reopen(self.data,True)
            self.assertEqual(call.call_count,1)

    def test_closing_or_stale(self):
        for reply in [self.response(closing=True),self.response(pid=43)]:
            with patch('urllib.request.urlopen',return_value=reply):
                self.assertFalse(module.reopen(self.data,True))

    def test_corrupt_record(self):
        self.runtime.write_text('{')
        self.assertFalse(module.reopen(self.data,True))

    @unittest.skipUnless(module.os.name=='nt','Windows mutex')
    def test_retry_after_release(self):
        kernel=MagicMock()
        kernel.CreateMutexW.side_effect=[11,12]
        with patch.object(module.ctypes,'WinDLL',return_value=kernel), patch.object(module.ctypes,'get_last_error',side_effect=[183,0]), patch.object(module,'reopen',return_value=False):
            self.assertEqual(module.acquire_instance(self.data,True),12)
            kernel.CloseHandle.assert_called_once()


if __name__=='__main__':unittest.main()
