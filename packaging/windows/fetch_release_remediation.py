"""Fetch pinned public notices/source/build provenance, recording exact hashes."""
from pathlib import Path
import urllib.request,hashlib,json
root=Path(__file__).resolve().parents[2];folder=root/'validation/release-provenance/downloads';folder.mkdir(parents=True,exist_ok=True)
urls={
 'react-three-fiber-9.7.0-LICENSE':'https://raw.githubusercontent.com/pmndrs/react-three-fiber/v9.7.0/LICENSE',
 'libraw-0.21.3-h0f5434b_0.conda':'https://conda.anaconda.org/conda-forge/win-64/libraw-0.21.3-h0f5434b_0.conda',
 'LibRaw-0.21.3.tar.gz':'https://www.libraw.org/data/LibRaw-0.21.3.tar.gz',
 'LibRaw-0.21.3-github.tar.gz':'https://codeload.github.com/LibRaw/LibRaw/tar.gz/refs/tags/0.21.3',
 'LibRaw-cmake-eb98e4325aef2ce85d2eb031c2ff18640ca616d3.tar.gz':'https://codeload.github.com/LibRaw/LibRaw-cmake/tar.gz/eb98e4325aef2ce85d2eb031c2ff18640ca616d3',
 'ocp-build-system-473331b00f8d64ae1a728eb657f34a4dc88e85cf.zip':'https://codeload.github.com/CadQuery/ocp-build-system/zip/473331b00f8d64ae1a728eb657f34a4dc88e85cf',
}
records=[]
for name,url in urls.items():
 path=folder/name
 if not path.exists():path.write_bytes(urllib.request.urlopen(url,timeout=60).read())
 records.append(dict(file=name,url=url,bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
(folder.parent/'downloads.json').write_text(json.dumps(records,indent=2));print(json.dumps(records,indent=2))
