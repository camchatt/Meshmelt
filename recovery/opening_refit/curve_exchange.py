"""A bounded curve representation for CAD readers that lose hyperbolic trims.

Keep cones analytic. Work on a fresh STEP import and return the original path
if the compatibility variant cannot pass the same independent topology checks.
"""
from pathlib import Path
import numpy as np
import cadquery as cq
from OCP.BRep import BRep_Builder,BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.StdFail import StdFail_NotDone
from mesh2cad.brep import write_step
from recovery.occ_tools import read_step
from recovery.topology_audit import step_audit
from .shared_trim import spline


def _replace(model):
    changes=[]
    for edge in cq.Shape.cast(model).Edges():
        if edge.geomType()!='HYPERBOLA':
            continue
        e=edge.wrapped
        if not e.Location().IsIdentity():
            return 0
        curve=BRepAdaptor_Curve(e)
        t=np.linspace(curve.FirstParameter(),curve.LastParameter(),65)
        alt=spline(t,np.array([curve.Value(x).Coord() for x in t]))
        error=max(alt.Value(x).Distance(curve.Value(x)) for x in np.linspace(t[0],t[-1],401))
        if not np.isfinite(error) or error>1.e-9:
            return 0
        changes.append((e,alt))
    builder=BRep_Builder()
    for e,alt in changes:
        builder.UpdateEdge(e,alt,BRep_Tool.Tolerance_s(e))
    return len(changes)


def compatible_step(path):
    """Run in a fresh candidate directory before full shape-to-mesh validation."""
    path=Path(path)
    trial=path.with_name(path.stem+'-conic.step')
    if trial.exists() or b'HYPERBOLA(' not in path.read_bytes():
        return path,0
    try:
        model=read_step(path)
        before=step_audit(path,shape=model)
        n=_replace(model)
        if not n or not BRepCheck_Analyzer(model,True,True,True).IsValid():
            return path,0
        if not write_step(model,trial,tolerance=1.e-7):
            return path,0
        after=step_audit(trial)
        if (after['exact_curve_on_surface_valid'] and after['brep_valid']
                and after['free_boundary_edges']==after['nonmanifold_or_invalid_edge_uses']==0
                and all(after[k]==before[k] for k in ('edges','faces','solids','shells'))):
            return trial,n
    except (IndexError,ValueError,ArithmeticError,RuntimeError,StdFail_NotDone):
        pass
    return path,0
