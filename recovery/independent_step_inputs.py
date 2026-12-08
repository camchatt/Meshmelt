"""Job-local independent native input snapshots; never bypass edited STEP reimports/checks."""
from pathlib import Path
import hashlib,tempfile,time
from OCP.BinTools import BinTools
from OCP.TopoDS import TopoDS_Shape
from .occ_tools import read_step

def digest(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

class IndependentStepInputs:
    """Parse each immutable STEP once, restore separate native shapes per edit.

    Native binary files are private, disposable transport of the imported shape,
    not validation evidence or user exports. Every returned shape remains subject
    to the ordinary/exact gates. Edited outputs must use the normal STEP reader.
    """
    def __init__(self,output):
        self.parent=Path(output).resolve();self.parent.mkdir(parents=True,exist_ok=True)
        self.temporary=tempfile.TemporaryDirectory(prefix='meshmelt-edit-import-',dir=self.parent)
        self.root=Path(self.temporary.name).resolve();self.entries={}
        self.stats={'step_imports':0,'independent_binary_restores':0,'step_import_seconds':0.,'binary_restore_seconds':0.}
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
    def close(self):
        if self.root.parent!=self.parent or not self.root.name.startswith('meshmelt-edit-import-'):
            raise RuntimeError('Unexpected private snapshot cleanup path')
        self.temporary.cleanup()
    def __call__(self,path):
        path=Path(path).resolve();sha=digest(path)
        if path not in self.entries:
            start=time.perf_counter();shape=read_step(path)
            if digest(path)!=sha:raise RuntimeError('Input STEP changed during independent import')
            snapshot=self.root/(str(len(self.entries))+'.binbrep')
            if not BinTools.Write_s(shape,str(snapshot)):raise RuntimeError('Lossless input snapshot failed')
            self.entries[path]=(sha,snapshot,digest(snapshot));self.stats['step_imports']+=1
            self.stats['step_import_seconds']+=time.perf_counter()-start
            return shape
        original,snapshot,binary_sha=self.entries[path]
        if sha!=original:raise RuntimeError('Input STEP changed during edit qualification')
        if digest(snapshot)!=binary_sha:raise RuntimeError('Private input snapshot changed')
        start=time.perf_counter();shape=TopoDS_Shape()
        if not BinTools.Read_s(shape,str(snapshot)) or shape.IsNull():raise RuntimeError('Independent input restoration failed')
        self.stats['independent_binary_restores']+=1;self.stats['binary_restore_seconds']+=time.perf_counter()-start
        return shape
