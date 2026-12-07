"""Fetch the pinned public third-party sources used for redistribution notices."""
from pathlib import Path
import json,hashlib,urllib.request
root=Path(__file__).resolve().parents[2]
cache=root/'data/standalone-sources';cache.mkdir(parents=True,exist_ok=True)
manifest=json.loads((Path(__file__).parent/'SOURCE-MANIFEST.json').read_text())
for record in manifest:
 path=cache/record['file']
 if not path.exists():
  print('Downloading',record['file'],flush=True)
  temporary=path.with_suffix(path.suffix+'.download')
  with urllib.request.urlopen(record['url'],timeout=120) as response,temporary.open('wb') as output:
   while chunk:=response.read(1024*1024):output.write(chunk)
  temporary.replace(path)
 if hashlib.sha256(path.read_bytes()).hexdigest()!=record['sha256']:raise RuntimeError('Source hash mismatch: '+str(path))
(cache/'manifest.json').write_text(json.dumps(manifest,indent=2))
print('All pinned source archives verified')
