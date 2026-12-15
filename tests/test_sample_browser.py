"""The restored RC25 sample assets are complete, unmodified and locally served."""
import hashlib
import json
import os
from pathlib import Path
import struct
import unittest
from urllib.request import urlopen
from urllib.error import HTTPError

ROOT=Path(__file__).resolve().parents[1]
ASSETS=ROOT/'frontend/public/assets/samples'
MANIFEST=json.loads((ASSETS/'PROVENANCE.json').read_text(encoding='utf8'))

class SampleAssetTests(unittest.TestCase):
    def test_all_source_assets_and_built_assets_match_their_hashes(self):
        self.assertEqual(len(MANIFEST['assets']),8)
        for record in MANIFEST['assets']:
            for folder in (ASSETS,ROOT/'frontend/dist/assets/samples'):
                data=(folder/record['file']).read_bytes()
                self.assertEqual(len(data),record['bytes'])
                self.assertEqual(hashlib.sha256(data).hexdigest(),record['sha256'])
            data=(ASSETS/record['file']).read_bytes()
            if record['file'].endswith('.webp'):
                self.assertEqual(data[:4],b'RIFF');self.assertEqual(data[8:12],b'WEBP')
            elif record['file'].endswith('.step'):
                self.assertTrue(data.startswith(b'ISO-10303-21;'));self.assertIn(b'END-ISO-10303-21;',data)

    def test_displayed_step_face_counts_match_downloaded_cad(self):
        import re
        from recovery.occ_tools import read_step,faces_of
        source=(ROOT/'frontend/src/components/SamplePicker.tsx').read_text(encoding='utf8')
        counts=re.findall(r'reference: "([^"]+)", stepFaceCount: (\d+)',source)
        self.assertEqual(len(counts),3)
        for filename,count in counts:
            self.assertEqual(len(faces_of(read_step(ASSETS/filename))),int(count),filename)

    def test_exact_catalog_mesh_counts_and_bolt_route_integrity(self):
        for filename,count in [('Lotus-Petal.stl',52254),('Twisted-Flower-Vase.stl',58080)]:
            data=(ASSETS/filename).read_bytes();self.assertEqual(struct.unpack_from('<I',data,80)[0],count)
            self.assertEqual(len(data),84+50*count)
        bolt=(ROOT/MANIFEST['bolt']['file']).read_bytes()
        self.assertEqual(hashlib.sha256(bolt).hexdigest(),MANIFEST['bolt']['sha256'])
        self.assertEqual(MANIFEST['bolt']['sha256'],'d852412ab1b73b6409dd1e366e3f68251e475fa70949b4d60cd816c9fc679670')
        self.assertEqual(struct.unpack_from('<I',bolt,80)[0],26062)

    @unittest.skipUnless(os.environ.get('MESHMELT_SAMPLE_SERVER_BASE'),'local UI server opt-in')
    def test_every_sample_asset_and_reference_downloads_over_http(self):
        base=os.environ['MESHMELT_SAMPLE_SERVER_BASE'].rstrip('/')
        for record in MANIFEST['assets']:
            with urlopen(base+'/assets/samples/'+record['file'],timeout=15) as response:data=response.read()
            self.assertEqual(hashlib.sha256(data).hexdigest(),record['sha256'])
        with self.assertRaises(HTTPError) as missing:urlopen(base+'/assets/samples/missing.stl',timeout=15)
        self.assertEqual(missing.exception.code,404)

if __name__=='__main__':unittest.main()
