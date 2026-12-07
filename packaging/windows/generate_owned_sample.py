"""Original MeshToCAD demonstration geometry. MIT licensed, 2026 contributors."""
from pathlib import Path
import json,hashlib
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox,BRepPrimAPI_MakeCylinder
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.StlAPI import StlAPI_Writer
from OCP.gp import gp_Ax2,gp_Pnt,gp_Dir

root=Path(__file__).resolve().parents[2];folder=root/'fixtures/mesh_recovery';folder.mkdir(exist_ok=True)
plate=BRepPrimAPI_MakeBox(40.,30.,6.).Shape()
hole=BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(20.,15.,-1.),gp_Dir(0,0,1)),5.,8.).Shape()
shape=BRepAlgoAPI_Cut(plate,hole).Shape();BRepMesh_IncrementalMesh(shape,.001,False,.1,True)
writer=StlAPI_Writer();writer.ASCIIMode=False
path=folder/'drilled-plate.stl'
if not writer.Write(shape,str(path)):raise RuntimeError('Original sample export failed')
(folder/'SAMPLE-PROVENANCE.json').write_text(json.dumps({'sample':'drilled-plate.stl','creator':'MeshToCAD contributors','created':'2026-12-04','license':'MIT','source':'Originally authored deterministic box-minus-cylinder construction; no third-party model asset.','dimensions_mm':{'plate':[40,30,6],'through_hole_diameter':10,'hole_center_xy':[20,15]},'generator':'packaging/windows/generate_owned_sample.py (included in source archive)','sha256':hashlib.sha256(path.read_bytes()).hexdigest()},indent=2))
print(path)
