"""Exact boundary-band construction between a fitted radial skin and source facets.

The source arrays are immutable. Only candidate boundary vertices move. A curved
boundary triangle uses its three exact curves, with an intentional collapsed
fourth surface side; no overlapping, zero-width transition ribbons are added.
"""
import numpy as np
import cadquery as cq
from OCP.BRep import BRep_Tool
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeVertex,
    BRepBuilderAPI_MakeWire, BRepBuilderAPI_MakeFace, BRepBuilderAPI_Sewing)
from OCP.BRepCheck import BRepCheck_Shell, BRepCheck_NoError
from OCP.BRepLib import BRepLib
from OCP.Geom import Geom_TrimmedCurve
from OCP.GeomConvert import GeomConvert
from OCP.GeomFill import GeomFill_BSplineCurves, GeomFill_StretchStyle
from OCP.TopAbs import TopAbs_REVERSED
from OCP.TopExp import TopExp
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Pnt, gp_Vec


def curved_triangle(edges, points):
    """Fill three calculated boundary curves; reject sampled local folds."""
    curves=[]
    for edge in edges:
        if not BRepLib.BuildCurve3d_s(edge,1e-8):
            raise ValueError('Could not construct exact boundary curve')
        adaptor=cq.Edge(edge)._geomAdaptor()
        raw=BRep_Tool.Curve_s(edge,0.,0.)
        if raw is None:raise ValueError('Boundary edge has no 3D curve')
        curve=GeomConvert.CurveToBSplineCurve_s(Geom_TrimmedCurve(raw,adaptor.FirstParameter(),adaptor.LastParameter()))
        if edge.Orientation()==TopAbs_REVERSED:curve.Reverse()
        curves.append(curve)
    surface=GeomFill_BSplineCurves(*curves,GeomFill_StretchStyle).Surface()
    face=BRepBuilderAPI_MakeFace(surface,1e-8).Face()
    if not cq.Face(face).isValid():raise ValueError('Invalid exact boundary triangle')
    normal=np.cross(points[1]-points[0],points[2]-points[0])
    norm=np.linalg.norm(normal)
    if norm<=1e-20:raise ValueError('Collapsed candidate boundary triangle')
    normal/=norm
    umin,umax,vmin,vmax=surface.Bounds();dots=[]
    for uu in (.001,.1,.5,.9,.999):
        for vv in (.001,.1,.5,.9,.999):
            point=gp_Pnt();du=gp_Vec();dv=gp_Vec()
            surface.D1(umin+(umax-umin)*uu,vmin+(vmax-vmin)*vv,point,du,dv)
            cross=np.cross(du.Coord(),dv.Coord());size=np.linalg.norm(cross)
            if size<=1e-24:raise ValueError('Singular candidate boundary triangle interior')
            dots.append(float(np.dot(cross,normal)/size))
    if min(abs(x) for x in dots)<1e-8 or (min(dots)<0<max(dots)):
        raise ValueError('Candidate curved boundary triangle folds; a wider transition is required')
    if np.median(dots)<0:face.Reverse()
    return face


def stitch(patches, boundary, vertices, triangles, replaced, max_motion):
    """Join fitted patches with candidate source triangles using exact edges.

    boundary contains (skin edge, source vertex index a, source vertex index b).
    Strict sewing is deliberately independent of a loose fit-selection tolerance.
    """
    candidate=np.array(vertices,copy=True);skin_vertices={};skin_edges={}
    for edge,a,b in boundary:
        a=int(a);b=int(b)
        if not BRepLib.BuildCurve3d_s(edge,1e-8):raise ValueError('Missing fitted boundary curve')
        for index,vertex in ((a,TopExp.FirstVertex_s(edge,True)),(b,TopExp.LastVertex_s(edge,True))):
            point=np.asarray(BRep_Tool.Pnt_s(vertex).Coord())
            if index in skin_vertices and np.linalg.norm(candidate[index]-point)>1e-7:
                raise ValueError('Fitted patches disagree at a shared source boundary vertex')
            candidate[index]=point;skin_vertices[index]=vertex
        key=tuple(sorted((a,b)))
        if key in skin_edges:raise ValueError('Fitted patches share a boundary requiring a separate seam repair')
        skin_edges[key]=(edge,a,b)
    motion=np.linalg.norm(candidate-vertices,axis=1)
    if motion.max()>max_motion:raise ValueError('Fitted boundary motion exceeds requested deviation')
    retained=triangles[~replaced];before=vertices[retained];after=candidate[retained]
    old=np.cross(before[:,1]-before[:,0],before[:,2]-before[:,0])
    new=np.cross(after[:,1]-after[:,0],after[:,2]-after[:,0])
    if np.any(np.einsum('ij,ij->i',old,new)<=0):
        raise ValueError('Fitted boundary would flip or collapse a retained feature triangle')
    vertex_cache={};edge_cache={}
    def vertex(index):
        if index not in vertex_cache:
            vertex_cache[index]=skin_vertices.get(index) or BRepBuilderAPI_MakeVertex(gp_Pnt(*candidate[index])).Vertex()
        return vertex_cache[index]
    def edge(a,b):
        a=int(a);b=int(b);key=tuple(sorted((a,b)))
        if key in skin_edges:
            result,x,_=skin_edges[key]
            return result if a==x else TopoDS.Edge_s(result.Reversed())
        if key not in edge_cache:edge_cache[key]=BRepBuilderAPI_MakeEdge(vertex(key[0]),vertex(key[1])).Edge()
        result=edge_cache[key]
        return result if a==key[0] else TopoDS.Edge_s(result.Reversed())
    sewing=BRepBuilderAPI_Sewing(1e-6);curved=0
    for patch in patches:sewing.Add(patch)
    for tri in retained:
        indexes=((tri[0],tri[1]),(tri[1],tri[2]),(tri[2],tri[0]))
        edges=[edge(a,b) for a,b in indexes]
        if any(tuple(sorted(map(int,pair))) in skin_edges for pair in indexes):
            face=curved_triangle(edges,candidate[tri]);curved+=1
        else:
            wire=BRepBuilderAPI_MakeWire()
            for item in edges:wire.Add(item)
            if not wire.IsDone():raise ValueError('Candidate feature triangle wire failed')
            face=BRepBuilderAPI_MakeFace(wire.Wire()).Face()
        sewing.Add(face)
    sewing.Perform();shape=cq.Shape.cast(sewing.SewedShape())
    if len(shape.Shells())!=1 or sewing.NbFreeEdges()!=0 or BRepCheck_Shell(shape.Shells()[0].wrapped).Closed()!=BRepCheck_NoError:
        raise ValueError('Exact boundary reconstruction did not form one closed shell')
    solid=cq.Solid.makeSolid(shape.Shells()[0]).fix()
    if not solid.isValid() or len(solid.Solids())!=1 or BRepCheck_Shell(solid.Shells()[0].wrapped).Closed()!=BRepCheck_NoError:
        raise ValueError('Exact boundary reconstruction did not form one valid solid')
    return solid,{'boundary_transition_faces':curved,'candidate_boundary_vertices_moved':int(np.count_nonzero(motion)),
        'max_boundary_motion_mm':float(motion.max()),'sewing_tolerance_mm':1e-6,
        'boundary_method':'exact three-curve B-spline triangle band; source remains immutable',
        'boundary_regularity_check':'25 interior parameter samples per curved transition; no local normal sign reversal',
        'boundary_regularity_limitation':'Sampled local regularity, not a global self-intersection certificate.'}
