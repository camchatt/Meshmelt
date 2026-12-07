"""Fail the release check on invalid UTF8 or known double-decoded UI glyphs."""
from pathlib import Path
import argparse,json

def check(folder):
    web=folder/'_internal/web'
    files=[path for path in web.rglob('*') if path.suffix in ('.html','.js','.css')]
    if not files:raise ValueError('No built frontend assets found')
    markers=('\u00c2\u00b7','\u00e2\u20ac\u201d','\u00e2\u20ac\u201c','\u00e2\u2014\u2021','\u00ef\u00bf\u00bd','\ufffd')
    for path in files:
        text=path.read_text(encoding='utf8')
        if any(marker in text for marker in markers):raise ValueError('Corrupted UI glyph encoding in '+str(path))
    return {'passed':True,'utf8_assets_checked':len(files)}

if __name__=='__main__':
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('folder',type=Path);args=parser.parse_args()
    print(json.dumps(check(args.folder)))
