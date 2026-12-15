"""Native boundary connectivity for CAD Euler characteristics.

Different wires may meet at an existing topological vertex. Their shared
vertex is already included in V-E, so treating them as disjoint inner holes
would count that connection twice. No geometric tolerance welding is used.
"""

def face_boundary_components(face):
    """Return (wire count, connected boundary components), using native identity."""
    from OCP.TopTools import TopTools_IndexedMapOfShape
    from OCP.TopExp import TopExp
    from OCP.TopAbs import TopAbs_WIRE,TopAbs_VERTEX
    wires=TopTools_IndexedMapOfShape();TopExp.MapShapes_s(face,TopAbs_WIRE,wires)
    count=wires.Extent()
    if count<=1:return count,count
    vertices=TopTools_IndexedMapOfShape();TopExp.MapShapes_s(face,TopAbs_VERTEX,vertices)
    parent=list(range(count));owner={}
    def find(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]];i=parent[i]
        return i
    for i in range(count):
        local=TopTools_IndexedMapOfShape();TopExp.MapShapes_s(wires.FindKey(i+1),TopAbs_VERTEX,local)
        for j in range(1,local.Extent()+1):
            key=vertices.FindIndex(local.FindKey(j))
            if key in owner:parent[find(i)]=find(owner[key])
            else:owner[key]=i
    return count,len({find(i) for i in range(count)})
