"""Surface-labelled validation proxy with explicit missing-cone handling."""
import math
import numpy as np
from .occ_tools import faces_of


def _proxy_faces(shape,partition_c0):
    """Temporary exact continuity partitions, retaining authoritative face IDs."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_BSplineSurface,GeomAbs_C1,GeomAbs_C0
    from OCP.ShapeUpgrade import ShapeUpgrade_ShapeDivideContinuity
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepTools import BRepTools
    faces=faces_of(shape);work=[];partitions=[]
    for parent,face in enumerate(faces):
        adaptor=BRepAdaptor_Surface(face)
        # Restrict this optimization to composed degree-one profile strips.
        # Rational circle charts can be only parametrically C0 while remaining
        # geometrically smooth; they do not need this proxy partition.
        eligible=False
        if partition_c0 and adaptor.GetType()==GeomAbs_BSplineSurface:
            spline=adaptor.BSpline()
            eligible=spline.VDegree()==1 and spline.NbVPoles()>2 and not spline.IsCNv(1)
        if not eligible:
            work.append((parent,face));continue
        operation=ShapeUpgrade_ShapeDivideContinuity(BRepBuilderAPI_Copy(face,True,False).Shape())
        operation.SetSurfaceCriterion(GeomAbs_C1);operation.SetBoundaryCriterion(GeomAbs_C0)
        operation.SetPCurveCriterion(GeomAbs_C0);operation.SetSurfaceSegmentMode(True)
        if not operation.Perform():raise ValueError('Exact C0 proxy partition failed')
        pieces=faces_of(operation.Result());maximum=0.
        if not pieces:raise ValueError('Exact C0 proxy partition produced no faces')
        for piece in pieces:
            child=BRepAdaptor_Surface(piece);u0,u1,v0,v1=BRepTools.UVBounds_s(piece)
            for u in np.linspace(u0,u1,9):
                for v in np.linspace(v0,v1,5):
                    maximum=max(maximum,adaptor.Value(float(u),float(v)).Distance(child.Value(float(u),float(v))))
            work.append((parent,piece))
        if maximum>1e-9:raise ValueError('Continuity partition changed the parent UV geometry')
        partitions.append({'parent_face_index':parent,'proxy_faces':len(pieces),'native_uv_identity_max_mm':maximum})
    return faces,work,partitions


def surface_proxy(shape,deflection,partition_c0=False,diagnostics=None,angular_deflection=.06):
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopAbs import TopAbs_REVERSED,TopAbs_IN,TopAbs_ON
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.GeomAbs import GeomAbs_Cone,GeomAbs_Plane,GeomAbs_Line
    from OCP.gp import gp_Pnt2d
    original_faces,work_faces,partitions=_proxy_faces(shape,partition_c0)
    working_shape=shape
    if partitions:
        from OCP.BRep import BRep_Builder
        from OCP.TopoDS import TopoDS_Compound
        working_shape=TopoDS_Compound();builder=BRep_Builder();builder.MakeCompound(working_shape)
        for _,face in work_faces:builder.Add(working_shape,face)
    if not np.isfinite(angular_deflection) or not 0<angular_deflection<=.5:raise ValueError('Angular mesh deflection must be in (0, 0.5] radians')
    BRepTools.Clean_s(working_shape);BRepMesh_IncrementalMesh(working_shape,deflection,False,angular_deflection,True)
    if diagnostics is not None:diagnostics.update({'authoritative_cad_faces':len(original_faces),'proxy_faces':len(work_faces),
                                                  'partitions':partitions,'method':'OCCT exact continuity partition on temporary faces; parent CAD and UV labels preserved'})
    vertices=[];triangles=[];labels=[];uvs=[];vertex_faces=[];missing=[]
    adaptors=[BRepAdaptor_Surface(f) for f in original_faces]
    for fi,face in work_faces:
        base=len(vertices);loc=TopLoc_Location();tri=BRep_Tool.Triangulation_s(face,loc)
        if tri is None or tri.NbTriangles()==0:
            if adaptors[fi].GetType()==GeomAbs_Plane:
                from OCP.TopExp import TopExp
                from OCP.TopAbs import TopAbs_VERTEX,TopAbs_WIRE,TopAbs_EDGE
                from OCP.TopTools import TopTools_IndexedMapOfShape
                from OCP.TopoDS import TopoDS
                from OCP.ShapeAnalysis import ShapeAnalysis_Surface
                from OCP.BRepAdaptor import BRepAdaptor_Curve
                points=TopTools_IndexedMapOfShape();wires=TopTools_IndexedMapOfShape();edges=TopTools_IndexedMapOfShape()
                TopExp.MapShapes_s(face,TopAbs_VERTEX,points);TopExp.MapShapes_s(face,TopAbs_WIRE,wires);TopExp.MapShapes_s(face,TopAbs_EDGE,edges)
                all_lines=all(not BRep_Tool.Degenerated_s(TopoDS.Edge_s(edges.FindKey(i))) and
                    BRepAdaptor_Curve(TopoDS.Edge_s(edges.FindKey(i))).GetType()==GeomAbs_Line for i in range(1,edges.Extent()+1))
                straight=edges.Extent()==3 and all_lines
                if points.Extent()==2 and edges.Extent()==2 and wires.Extent()==1 and all_lines:
                    endpoints=[BRep_Tool.Pnt_s(TopoDS.Vertex_s(points.FindKey(i))) for i in (1,2)]
                    from OCP.Bnd import Bnd_Box
                    from OCP.BRepBndLib import BRepBndLib
                    bounds=Bnd_Box();BRepBndLib.AddOptimal_s(face,bounds,False,False)
                    box=np.asarray(bounds.Get()).reshape(2,3)
                    diameter=float(np.linalg.norm(box[1]-box[0]))
                    if np.isfinite(box).all() and diameter<=deflection/4:
                        # STEP healing can collapse a tiny source sliver to two
                        # opposed straight edges. Represent that boundary as a
                        # segment, disclose a conservative diameter error, and
                        # charge this bound against fidelity acceptance.
                        surface=ShapeAnalysis_Surface(BRep_Tool.Surface_s(face))
                        for point in (endpoints[0],endpoints[1],endpoints[0]):
                            uv=surface.ValueOfUV(point,1e-10)
                            vertices.append([point.X(),point.Y(),point.Z()]);uvs.append([uv.X(),uv.Y()]);vertex_faces.append(fi)
                        triangles.append([base,base+1,base+2]);labels.append(fi)
                        missing.append({'face_index':fi,'kind':'plane','fallback':'collapsed straight planar boundary',
                                        'proxy_error_bound_mm':diameter,'boundary_diameter_mm':diameter})
                        continue
                if points.Extent()==3 and wires.Extent()==1 and straight:
                    surface=ShapeAnalysis_Surface(BRep_Tool.Surface_s(face))
                    for i in range(1,4):
                        point=BRep_Tool.Pnt_s(TopoDS.Vertex_s(points.FindKey(i)));uv=surface.ValueOfUV(point,1e-10)
                        vertices.append([point.X(),point.Y(),point.Z()]);uvs.append([uv.X(),uv.Y()]);vertex_faces.append(fi)
                    xyz=np.asarray(vertices[-3:]);normal=np.cross(xyz[1]-xyz[0],xyz[2]-xyz[0])
                    if np.linalg.norm(normal)==0:raise ValueError('Planar BRep triangle has zero area')
                    axis=adaptors[fi].Plane().Axis().Direction();desired=np.array([axis.X(),axis.Y(),axis.Z()])
                    if face.Orientation()==TopAbs_REVERSED:desired=-desired
                    indices=[base,base+1,base+2]
                    if normal@desired<0:indices.reverse()
                    triangles.append(indices);labels.append(fi)
                    missing.append({'face_index':fi,'kind':'plane','fallback':'exact triangular planar BRep boundary'})
                    continue
            if adaptors[fi].GetType()!=GeomAbs_Cone:raise ValueError(f'Validation mesher omitted unsupported face {fi}; no proxy fidelity claim possible')
            u0,u1,v0,v1=BRepTools.UVBounds_s(face)
            # Full rectangular periodic cone patch; midpoint trim classification
            # prevents extrapolating arbitrary UV rectangles outside a trimmed face.
            radius=max(abs(adaptors[fi].Cone().RefRadius()+v*math.sin(adaptors[fi].Cone().SemiAngle())) for v in (v0,v1))
            nu=max(8,int(math.ceil((u1-u0)*math.sqrt(max(radius,deflection)/(8*deflection)))))
            nv=4
            uv=np.asarray([(u,v) for v in np.linspace(v0,v1,nv+1) for u in np.linspace(u0,u1,nu+1)])
            for u,v in uv:
                p=adaptors[fi].Value(float(u),float(v));vertices.append([p.X(),p.Y(),p.Z()]);uvs.append([u,v]);vertex_faces.append(fi)
            for j in range(nv):
                for i in range(nu):
                    a=j*(nu+1)+i;b=a+1;c=a+nu+1;d=c+1
                    state=BRepClass_FaceClassifier(face,gp_Pnt2d(float((uv[a,0]+uv[d,0])/2),float((uv[a,1]+uv[d,1])/2)),1e-7).State()
                    if state not in (TopAbs_IN,TopAbs_ON):continue
                    triangles.extend([[base+a,base+b,base+d],[base+a,base+d,base+c]]);labels.extend([fi,fi])
            missing.append({'face_index':fi,'kind':'cone','fallback':'trim-classified UV grid for validation only','u_segments':nu,'v_segments':nv})
            continue
        if not tri.HasUVNodes():raise ValueError('Validation tessellation lacks UV nodes')
        tr=loc.Transformation()
        for i in range(1,tri.NbNodes()+1):
            p=tri.Node(i).Transformed(tr);uv=tri.UVNode(i)
            vertices.append([p.X(),p.Y(),p.Z()]);uvs.append([uv.X(),uv.Y()]);vertex_faces.append(fi)
        reverse=face.Orientation()==TopAbs_REVERSED
        for i in range(1,tri.NbTriangles()+1):
            a,b,c=tri.Triangle(i).Get();indices=[base+a-1,base+b-1,base+c-1]
            triangles.append(indices[::-1] if reverse else indices);labels.append(fi)
    return np.asarray(vertices),np.asarray(triangles),np.asarray(labels),np.asarray(uvs),np.asarray(vertex_faces),adaptors,missing


def exact_surface_points(uv,face_labels,adaptors):
    points=np.empty((len(uv),3))
    for i,((u,v),fi) in enumerate(zip(uv,face_labels)):
        p=adaptors[fi].Value(float(u),float(v));points[i]=[p.X(),p.Y(),p.Z()]
    return points
