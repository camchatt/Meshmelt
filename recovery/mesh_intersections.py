"""Local source-mesh crossing diagnostics using installed VTK and libigl core.

Source preflight for confirmed nonadjacent crossings; not a global certificate.
Pairs sharing source vertices are deliberately excluded and reported as a limit.
"""
from pathlib import Path
import argparse,hashlib,json,time
import numpy as np


def nonadjacent_crossings(mesh,max_hits=100,progress=None):
    import igl
    from vtkmodules.vtkCommonCore import vtkPoints,vtkIdList
    from vtkmodules.vtkCommonDataModel import vtkCellArray,vtkPolyData,vtkCellTreeLocator
    from vtkmodules.util.numpy_support import numpy_to_vtk,numpy_to_vtkIdTypeArray
    if max_hits<1:raise ValueError('max_hits must be positive')
    start=time.perf_counter();tri=np.asarray(mesh.triangles);faces=np.asarray(mesh.faces,dtype=np.int64)
    if len(faces)>500000:raise ValueError('Diagnostic supports at most 500,000 triangles')
    points=vtkPoints();points.SetData(numpy_to_vtk(np.asarray(mesh.vertices),deep=True))
    cells=vtkCellArray();cells.SetCells(len(faces),numpy_to_vtkIdTypeArray(np.column_stack((np.full(len(faces),3,dtype=np.int64),faces)).ravel(),deep=True))
    poly=vtkPolyData();poly.SetPoints(points);poly.SetPolys(cells)
    locator=vtkCellTreeLocator();locator.SetDataSet(poly);locator.BuildLocator()
    boxes=np.column_stack((tri.min(axis=1),tri.max(axis=1)));tested=0;hits=[];complete=True
    last_update = time.monotonic()
    for i,bounds in enumerate(boxes):
        if progress and (i % 256 == 0) and time.monotonic() - last_update >= 2:
            progress('inspect_intersections', f'Checking crossings near triangle {i:,} of {len(faces):,}')
            last_update = time.monotonic()
        ids=vtkIdList();locator.FindCellsWithinBounds(bounds[[0,3,1,4,2,5]],ids)
        candidates=np.fromiter((ids.GetId(n) for n in range(ids.GetNumberOfIds())),dtype=np.int64);candidates=candidates[candidates>i]
        if len(candidates):
            b=boxes[candidates];candidates=candidates[np.all(b[:,:3]<=bounds[3:],axis=1)&np.all(b[:,3:]>=bounds[:3],axis=1)]
        if len(candidates):
            candidates=candidates[~np.any(faces[candidates,:,None]==faces[i][None,None,:],axis=(1,2))]
        # Locator traversal order is unspecified; use source IDs for stable capped hits.
        for j in np.sort(candidates):
            j=int(j);tested+=1
            hit,coplanar,a,b=igl.tri_tri_intersection_test_3d(*(np.asarray(v).reshape(1,3) for v in [*tri[i],*tri[j]]))
            if not hit:continue
            record={'triangles':[i,j],'coplanar':bool(coplanar),'classification':'coplanar_contact_requires_review' if coplanar else 'noncoplanar_intersection'}
            if not coplanar:
                endpoints=np.asarray([a,b],dtype=float).reshape(2,3)
                if np.isfinite(endpoints).all():
                    record.update(start=endpoints[0].tolist(),end=endpoints[1].tolist(),segment_length_mm=float(np.linalg.norm(endpoints[1]-endpoints[0])))
                else:record['classification']='noncoplanar_intersection_without_finite_endpoints'
            hits.append(record)
            if len(hits)>=max_hits:complete=False;break
        if not complete:break
    return {'method':'VTK cell-tree locator and exact AABB filtering; libigl core triangle intersection test','triangles':len(faces),'tested_nonadjacent_bbox_pairs':tested,'exhausted_nonadjacent_pairs':complete,'hit_limit':max_hits,'hits':hits,'seconds':time.perf_counter()-start,'no_intersection_certified':False,'limitations':['Shared-vertex pairs are excluded.','Coplanar contacts require separate overlap analysis.','Floating-point triangle predicates are diagnostic evidence, not a certified global intersection proof.']}


ALGORITHM_VERSION=4


def cache_source_audit(source,report_path,nonadjacent,adjacent=None):
    from converter_app.atomic_json import write_json_atomic
    source=Path(source)
    with source.open('rb') as stream:sha=hashlib.file_digest(stream,'sha256').hexdigest()
    report=dict(nonadjacent);report['nonadjacent_crossing_audit']=nonadjacent
    if adjacent is not None:report['adjacent_crossing_audit']=adjacent
    hits=list(nonadjacent.get('hits',[]))+list((adjacent or {}).get('hits',[]))
    complete=bool(nonadjacent.get('exhausted_nonadjacent_pairs')) and bool((adjacent or {}).get('exhausted_shared_vertex_pairs'))
    passed=complete and not hits
    report.update(hits=hits,passed=passed,status='detected' if hits else ('no_crossings_detected' if passed else 'not_checked'),
                  source_sha256=sha,source_immutable=True,algorithm_version=ALGORITHM_VERSION,
                  message='Surface crossings remain in the working mesh; conversion is blocked and the original is preserved.' if hits else ('No crossings detected by complete nonadjacent and shared-vertex scans.' if passed else nonadjacent.get('reason','Surface-crossing checks are incomplete.')),
                  launch_constraint='Working geometry must pass surface-crossing checks; no CAD acceptance tolerance is relaxed.')
    write_json_atomic(Path(report_path),report);return report


def check_source_file(source,report_path,progress=None):
    import trimesh
    from .mesh_repair import _indexed
    from .mesh_crossing_repair import adjacent_crossings
    source=Path(source);report_path=Path(report_path)
    with source.open('rb') as stream:before=hashlib.file_digest(stream,'sha256').hexdigest()
    if report_path.is_file():
        try:
            cached=json.loads(report_path.read_text())
            if cached.get('source_sha256')==before and cached.get('algorithm_version')==ALGORITHM_VERSION and isinstance(cached.get('passed'),bool):return cached
        except (OSError,ValueError):pass
    if progress:progress('inspect_intersections','Checking source surface crossings')
    mesh=_indexed(trimesh.load(str(source),force='mesh',process=False));adjacent=None
    if len(mesh.faces)>500000:report={'status':'not_checked','passed':False,'hits':[],'reason':'CAD conversion supports at most 500,000 triangles.'}
    else:
        report=nonadjacent_crossings(mesh,progress=progress)
        if not report['hits'] and report['exhausted_nonadjacent_pairs']:adjacent=adjacent_crossings(mesh)
    with source.open('rb') as stream:after=hashlib.file_digest(stream,'sha256').hexdigest()
    if before!=after:raise RuntimeError('Source changed during surface-crossing inspection')
    return cache_source_audit(source,report_path,report,adjacent)
