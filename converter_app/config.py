"""Resource and writable-state paths for developer and standalone runtimes."""
from __future__ import annotations
import os
from pathlib import Path
REPO_ROOT = Path(os.environ.get('MESH_TO_CAD_RESOURCE_ROOT',Path(__file__).resolve().parents[1])).resolve()
DATA_DIR = Path(os.environ.get('MESH_TO_CAD_DATA_DIR',REPO_ROOT/'data')).resolve()
BACKEND_DIR = Path(__file__).resolve().parents[1]
