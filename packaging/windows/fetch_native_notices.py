from pathlib import Path
import urllib.request,json,concurrent.futures
import os
base=Path(os.environ.get('MESH_TO_CAD_PACKAGE_DIR','data/standalone-dist-final/MeshToCAD'))/'licenses/native-dependencies';base.mkdir(parents=True,exist_ok=True)
urls={
'zlib-LICENSE.txt':'https://raw.githubusercontent.com/madler/zlib/v1.3.1/LICENSE',
'zstd-LICENSE.txt':'https://raw.githubusercontent.com/facebook/zstd/v1.5.6/LICENSE',
'libdeflate-COPYING.txt':'https://raw.githubusercontent.com/ebiggers/libdeflate/v1.20/COPYING',
'libpng-LICENSE.txt':'https://raw.githubusercontent.com/pnggroup/libpng/v1.6.43/LICENSE',
'libjpeg-turbo-LICENSE.md':'https://raw.githubusercontent.com/libjpeg-turbo/libjpeg-turbo/3.0.2/LICENSE.md',
'libwebp-COPYING.txt':'https://raw.githubusercontent.com/webmproject/libwebp/v1.3.2/COPYING',
'lcms2-COPYING.txt':'https://raw.githubusercontent.com/mm2/Little-CMS/master/LICENSE',
'Lerc-LICENSE.txt':'https://raw.githubusercontent.com/Esri/lerc/v4.0.0/LICENSE',
'OpenEXR-LICENSE.md':'https://raw.githubusercontent.com/AcademySoftwareFoundation/openexr/v3.2.3/LICENSE.md',
'Imath-LICENSE.md':'https://raw.githubusercontent.com/AcademySoftwareFoundation/Imath/v3.1.11/LICENSE.md',
'xz-COPYING.txt':'https://raw.githubusercontent.com/tukaani-project/xz/v5.4.6/COPYING',
'libtiff-COPYRIGHT.txt':'https://raw.githubusercontent.com/vadz/libtiff/master/COPYRIGHT',
'expat-COPYING.txt':'https://raw.githubusercontent.com/libexpat/libexpat/R_2_6_2/expat/COPYING',
}
def one(item):
 name,url=item
 try:
  data=urllib.request.urlopen(url,timeout=20).read();(base/name).write_bytes(data);return {'file':name,'license_reference_url':url,'bytes':len(data)}
 except Exception as e:return {'file':name,'url':url,'error':str(e)}
with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:results=list(executor.map(one,urls.items()))
(base/'REFERENCE-URLS.json').write_text(json.dumps(results,indent=2));print(json.dumps(results,indent=2))
