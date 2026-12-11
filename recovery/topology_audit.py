"""Independent incidence/link audit. Geometric self-intersections are not tested."""
from __future__ import annotations
from collections import Counter, defaultdict
from pathlib import Path
import argparse
import hashlib
import json
import numpy as np


def mesh_incidence(vertices, faces):
    vertices, faces = np.asarray(vertices), np.asarray(faces, dtype=int)
    edge_faces = defaultdict(list)
    links = defaultdict(list)
    degenerate = 0
    for fi, (a, b, c) in enumerate(faces):
        if len({int(a), int(b), int(c)}) != 3:
            degenerate += 1
            continue
        for u, v in ((a,b),(b,c),(c,a)):
            edge_faces[tuple(sorted((int(u),int(v))))].append((fi, 1 if u<v else -1))
        for v, a, b in ((a,b,c),(b,c,a),(c,a,b)):
            links[int(v)].append((int(a),int(b)))
    bad_links=[]; boundary_links=0
    for vertex, edges in links.items():
        graph=defaultdict(list)
        for a,b in edges: graph[a].append(b); graph[b].append(a)
        reached=set(); stack=[next(iter(graph))]
        while stack:
            v=stack.pop()
            if v not in reached: reached.add(v); stack.extend(graph[v])
        degree=Counter(len(v) for v in graph.values())
        cycle=len(reached)==len(graph) and set(degree)=={2}
        path=len(reached)==len(graph) and degree.get(1)==2 and set(degree)<={1,2}
        if path: boundary_links+=1
        elif not cycle: bad_links.append(vertex)
    face_keys=[tuple(sorted(map(int,f))) for f in faces]
    counts=Counter(face_keys)
    referenced=len(set(map(int,faces.ravel())))
    return {'vertices':len(vertices),'referenced_vertices':referenced,'triangles':len(faces),
            'edges':len(edge_faces),'euler_characteristic':referenced-len(edge_faces)+len(faces),
            'boundary_edges':sum(len(v)==1 for v in edge_faces.values()),
            'nonmanifold_edges':sum(len(v)>2 for v in edge_faces.values()),
            'inconsistent_winding_edges':sum(len(v)==2 and v[0][1]==v[1][1] for v in edge_faces.values()),
            'duplicate_triangles':sum(n-1 for n in counts.values()),'collapsed_index_triangles':degenerate,
            'nonmanifold_vertex_links':len(bad_links),'nonmanifold_vertex_ids':bad_links,
            'boundary_vertex_links':boundary_links,
            'self_intersections':'not tested; incidence and vertex links do not rule them out'}


def weld(vertices, faces, tolerance=0.):
    unique, inverse=np.unique(vertices,axis=0,return_inverse=True)
    if tolerance:
        from scipy.spatial import cKDTree
        parent=np.arange(len(unique))
        def root(a):
            while parent[a]!=a: parent[a]=parent[parent[a]]; a=parent[a]
            return a
        for a,b in cKDTree(unique).query_pairs(tolerance):
            a,b=root(a),root(b)
            if a!=b: parent[b]=a
        roots=np.array([root(i) for i in range(len(unique))])
        selected,renumber=np.unique(roots,return_inverse=True)
        return unique[selected],renumber[inverse][faces]
    return unique,inverse[faces]


def stl_audit(path):
    import trimesh
    mesh=trimesh.load(str(path),force='mesh',process=False)
    results={'raw_triangle_soup':mesh_incidence(mesh.vertices,mesh.faces)}
    for name,tol in [('exact_coordinate_weld',0.),('weld_0_000001_mm',1e-6),('weld_0_01_mm',.01)]:
        v,f=weld(mesh.vertices,mesh.faces,tol)
        results[name]=mesh_incidence(v,f)
    results['interpretation']='Raw STL stores repeated triangle vertices. Raw unshared edges alone are not evidence of missing faces. Welding is reported separately, not silently repaired.'
    return results


def step_audit(path,shape=None):
    from OCP.STEPControl import STEPControl_Reader
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.TopExp import TopExp,TopExp_Explorer
    from OCP.TopAbs import TopAbs_FACE,TopAbs_EDGE,TopAbs_SOLID,TopAbs_SHELL
    from OCP.TopTools import TopTools_IndexedMapOfShape
    from OCP.TopoDS import TopoDS
    from OCP.BRep import BRep_Tool
    from OCP.BRepCheck import BRepCheck_Analyzer
    if shape is None:
        reader=STEPControl_Reader()
        if reader.ReadFile(str(path))!=IFSelect_RetDone: raise ValueError('STEP read failed')
        reader.TransferRoots(); shape=reader.OneShape()
    maps={}
    for name,kind in [('faces',TopAbs_FACE),('edges',TopAbs_EDGE),('solids',TopAbs_SOLID),('shells',TopAbs_SHELL)]:
        m=TopTools_IndexedMapOfShape(); TopExp.MapShapes_s(shape,kind,m); maps[name]=m
    users=defaultdict(list)
    for i in range(1,maps['faces'].Extent()+1):
        face=TopoDS.Face_s(maps['faces'].FindKey(i)); explorer=TopExp_Explorer(face,TopAbs_EDGE)
        while explorer.More():
            edge=TopoDS.Edge_s(explorer.Current()); key=maps['edges'].FindIndex(edge)
            users[key].append(i); explorer.Next()
    free=[]; bad=[]; seams=[]; degenerate=[]
    for i in range(1,maps['edges'].Extent()+1):
        edge=TopoDS.Edge_s(maps['edges'].FindKey(i)); u=users[i]
        if BRep_Tool.Degenerated_s(edge): degenerate.append(i); continue
        distinct=set(u)
        if len(distinct)>2 or len(u)>2: bad.append(i)
        elif len(u)==1: free.append(i)
        elif len(distinct)==1:
            face=TopoDS.Face_s(maps['faces'].FindKey(next(iter(distinct))))
            if BRep_Tool.IsClosed_s(edge,face): seams.append(i)
            else: bad.append(i)
    return {'brep_valid':bool(BRepCheck_Analyzer(shape,True,True,False).IsValid()),
            'exact_curve_on_surface_valid':bool(BRepCheck_Analyzer(shape,True,True,True).IsValid()),
            **{name:m.Extent() for name,m in maps.items()},'free_boundary_edges':len(free),
            'nonmanifold_or_invalid_edge_uses':len(bad),'valid_periodic_seam_edges':len(seams),
            'degenerate_edges':len(degenerate),'free_edge_ids':free,'invalid_edge_ids':bad,
            'edge_use_histogram':dict(Counter(len(v) for v in users.values())),
            'limitation':'Checks shared topological edge incidence, periodic seams and ordinary plus exact curve-on-surface BRepCheck; no independent geometric self-intersection or external CAD import certification.'}


def main():
    p=argparse.ArgumentParser(__doc__); p.add_argument('--mesh',type=Path,required=True)
    p.add_argument('--step',type=Path,required=True); p.add_argument('--output',type=Path,required=True)
    a=p.parse_args(); result={'source':str(a.mesh),'source_sha256':hashlib.sha256(a.mesh.read_bytes()).hexdigest(),
                            'step':str(a.step),'step_sha256':hashlib.sha256(a.step.read_bytes()).hexdigest(),
                            'mesh':stl_audit(a.mesh),'step_topology':step_audit(a.step)}
    a.output.write_text(json.dumps(result,indent=2)); print(json.dumps(result['step_topology'],indent=2))


if __name__=='__main__': main()
