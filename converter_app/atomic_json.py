"""Small bounded atomic JSON publication, tolerant of Windows read handles."""
from pathlib import Path
import json,time,uuid

def write_json_atomic(path,value,*,default=None):
    path=Path(path);temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    temporary.write_text(json.dumps(value,indent=2,default=default),encoding='utf8')
    try:
        for attempt in range(51):
            try:temporary.replace(path);return
            except PermissionError:
                if attempt==50:raise
                time.sleep(.02)
    finally:
        if temporary.exists():
            try:temporary.unlink()
            except OSError:pass
