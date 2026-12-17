"""Cross-platform, source-supported resampling of one analytic round feature.
This is a proposal only; the shared crossing-repair validator must approve the
serialized mesh and bound its bidirectional displacement before adoption.
"""
from pathlib import Path
import trimesh
from .rounded_stock_fit import build
from .mesh_repair import _indexed

def repair_candidate(mesh, folder, *, tolerance=.1):
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.StlAPI import StlAPI_Writer

    # Fitting uses only input samples; no reference CAD or hidden model is used.
    shape, evidence = build(mesh, tolerance)
    if shape is None:
        return None, evidence
    path=Path(folder)/'rounded-stock-proposal.stl'
    BRepMesh_IncrementalMesh(shape, min(.02, tolerance*.2), False, .18, True)
    writer=StlAPI_Writer()
    writer.ASCIIMode=False
    if not writer.Write(shape,str(path)):
        return None, {**evidence, 'supported':False, 'reason':'Native surface tessellation failed'}
    candidate=_indexed(trimesh.load(str(path),force='mesh',process=False))
    # Native spherical-pole tessellation can contain a collapsed triangle.
    # Remove only degenerate/duplicate proposal facets; the full common
    # closure and crossing audit still decides whether the result is usable.
    before=len(candidate.faces)
    candidate.update_faces(candidate.nondegenerate_faces() & candidate.unique_faces())
    candidate.remove_unreferenced_vertices()
    return candidate, {**evidence, 'removed_degenerate_or_duplicate_facets':before-len(candidate.faces), 'repair':'source-fitted analytic stock retessellation',
                       'triangles':len(candidate.faces),
                       'candidate_euler_number':int(candidate.euler_number)}
