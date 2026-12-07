import numpy as np
from recovery.topology_audit import mesh_incidence,weld,step_audit


def tetra(offset=0):
    return np.array([[0,0,0],[1,0,0],[0,1,0],[0,0,1]],float)+offset,np.array([[0,2,1],[0,1,3],[1,2,3],[2,0,3]])


def test_closed_mesh_and_missing_face():
    v,f=tetra(); good=mesh_incidence(v,f)
    assert good['boundary_edges']==good['nonmanifold_vertex_links']==0
    bad=mesh_incidence(v,f[:-1]); assert bad['boundary_edges']==3


def test_touching_shells_have_nonmanifold_vertex_without_bad_edge():
    v,f=tetra(); v2,f2=tetra(-1)
    v2[3]=v[0]  # Two tetrahedral shells share just one point.
    vertices,faces=weld(np.vstack([v,v2]),np.vstack([f,f2+4]))
    result=mesh_incidence(vertices,faces)
    assert result['nonmanifold_edges']==0
    assert result['nonmanifold_vertex_links']==1


def test_exact_and_tolerance_welding_are_distinct():
    v=np.array([[0.,0,0],[0,0,.0000005],[1,0,0]])
    f=np.array([[0,1,2]])
    assert len(weld(v,f)[0])==3
    assert len(weld(v,f,1e-6)[0])==2


def test_parametric_step_reports_exact_curve_on_surface_validation(tmp_path):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from mesh2cad.brep import write_step
    path=tmp_path/'known-box.step'
    assert write_step(BRepPrimAPI_MakeBox(2.,3.,4.).Shape(),str(path))
    audit=step_audit(path)
    assert audit['brep_valid'] is True
    assert audit['exact_curve_on_surface_valid'] is True
    assert audit['solids']==1 and audit['free_boundary_edges']==0
