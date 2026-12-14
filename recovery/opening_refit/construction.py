"""Bounded constructive search for stock with pockets, rounds and intersecting cuts.

Proposals use only the input mesh. A retained STEP is only read by the separate
paired refit. Reconstruction programs describe equivalent shapes, not provenance.
"""
from __future__ import annotations
from pathlib import Path
import argparse
import json
import tempfile

import cadquery as cq
import numpy as np
import trimesh
from OCP.StdFail import StdFail_NotDone

from mesh2cad.brep import write_step
from mesh2cad.fit import _circle2d
from recovery.occ_tools import tessellate
from recovery.validation import DistanceIndex, validate
from recovery.topology_audit import step_audit


def _frame(mesh):
    if not mesh.is_volume or mesh.body_count != 1:
        raise ValueError('Expected one oriented closed mesh')
    transform, span = trimesh.bounds.oriented_bounds(mesh, angle_digits=2)
    if min(span) < .1:
        raise ValueError('Degenerate stock')
    transform[:3, 3] += span/2
    local = mesh.copy().apply_transform(transform)
    return local, span, transform


def _planes(mesh, span):
    """Axis-aligned material-facing support surfaces, including interrupted ones."""
    v = mesh.vertices
    out = []
    for i in range(3):
        mask = np.abs(mesh.face_normals[:, i]) > 1-1.e-7
        indices = np.flatnonzero(mask)
        z = mesh.triangles_center[indices, i]
        if not len(z):
            raise ValueError('No orthogonal support frame')
        order = z.argsort()
        groups = np.split(indices[order], np.flatnonzero(np.diff(z[order])>.0003)+1)
        for g in groups:
            area = mesh.area_faces[g].sum()
            if area < np.prod(np.delete(span,i))*.001:
                continue
            h = np.average(mesh.triangles_center[g,i], weights=mesh.area_faces[g])
            points = v[np.unique(mesh.faces[g])]
            if np.ptp(points[:,i]) > .001:
                continue
            out.append((i, float(h), points, float(np.sign(mesh.face_normals[g[0],i]))))
    outer = [q for q in out if min(q[1], span[q[0]]-q[1]) < .001]
    if len(outer) != 6:
        raise ValueError('Stock does not have six supported planes')
    return outer, [q for q in out if min(q[1],span[q[0]]-q[1]) >= .001]


def _rim_radius(outer, span):
    setbacks = []
    for axis,h,points,_ in outer:
        for j in range(3):
            if j!=axis:
                setbacks.extend([points[:,j].min(),span[j]-points[:,j].max()])
    r = float(np.median(setbacks))
    if sum(abs(np.asarray(setbacks)-r) < .001) < 16:
        raise ValueError('Inconsistent stock edge offsets')
    return r if r>.001 else 0.


def _pocket(mesh, span, outer, inner):
    # A single closed internal floor, four wall planes or a circular section.
    if not 1<=len(inner)<=5 or mesh.euler_number!=2:
        return None
    candidates = []
    for i,h,points,normal in inner:
        ids = [j for j in range(3) if j!=i]
        if any(min(points[:,j].min(),span[j]-points[:,j].max())<.001 for j in ids):
            continue
        mouth = span[i] if normal>0 else 0.
        rim = next(q[2] for q in outer if q[0]==i and abs(q[1]-mouth)<.001)
        rim = rim[np.all((rim[:,ids]>.001)&(rim[:,ids]<span[ids]-.001),axis=1)]
        if len(rim)<4:
            continue
        if len(rim)>=12:
            x,y,r = _circle2d(*rim[:,ids].T)
            rho = np.linalg.norm(rim[:,ids]-[x,y],axis=1)
            if np.max(abs(rho-r))>.0005:
                continue
            radius = float(r-np.median(np.linalg.norm(points[:,ids]-[x,y],axis=1)))
            shape = dict(kind='circular',center=[float(x),float(y)],radius=float(r))
        elif len(rim)==4 and len(inner)==5:
            low, high = rim[:,ids].min(0), rim[:,ids].max(0)
            offsets = np.r_[points[:,ids].min(0)-low,high-points[:,ids].max(0)]
            if np.ptp(offsets)>.001:
                continue
            radius = float(np.mean(offsets))
            shape = dict(kind='rectangular',low=low.tolist(),high=high.tolist())
        else:
            continue
        if radius<-.001 or radius>=abs(h-mouth):
            continue
        candidates.append(dict(axis=i, floor=h, outward=normal, opening=shape,
                               round_mm=radius if radius>.001 else 0.))
    return candidates[0] if len(candidates)==1 else None


def _notch(span,inner):
    # The two opposed walls give width. The third is the stop of a through cut.
    if len(inner)!=3:
        return None
    for i in range(3):
        walls = sorted((q[1],q[3]) for q in inner if q[0]==i)
        if len(walls)!=2 or walls[0][1]!=1 or walls[1][1]!=-1:
            continue
        j,h,_,n = next(q for q in inner if q[0]!=i)
        a,b = -np.ones(3),span+1.
        a[i], b[i] = walls[0][0],walls[1][0]
        if n>0:
            a[j] = h
        else:
            b[j] = h
        return dict(low=a.tolist(), high=b.tolist())


def _bore(mesh,span,outer,notch=None):
    for i in range(3):
        ids = [j for j in range(3) if j!=i]
        rings=[]
        for axis,_,points,_ in outer:
            if axis!=i:
                continue
            p=points[:,ids]
            # Ignore the outer contact polygon, whose corners sit inside a filleted box.
            keep=np.all((p>p.min(0)+.0005)&(p<p.max(0)-.0005),axis=1)
            if notch is not None:
                near = np.all((points>=np.array(notch['low'])-.0005)&
                              (points<=np.array(notch['high'])+.0005),axis=1)
                keep &= ~near
            if keep.sum()<12:
                break
            x,y,r=_circle2d(*p[keep].T)
            if np.max(abs(np.linalg.norm(p[keep]-[x,y],axis=1)-r))>.001:
                break
            rings.append([x,y,r])
        if len(rings)!=2 or np.max(np.ptp(rings,axis=0))>.001:
            continue
        x,y,r=np.mean(rings,axis=0)
        return dict(axis=i,center=[float(x),float(y)],radius=float(r))


def _parallel_bores(mesh, span, count):
    """Pair individual loops on opposite planes. Reject blind or unmatched bores."""
    from mesh2cad.freeform import _boundary_loops
    from scipy.optimize import linear_sum_assignment
    for i in range(3):
        ends=[]
        for h in [0,span[i]]:
            mask=np.max(abs(mesh.triangles[:,:,i]-h),axis=1)<.0001
            if not mask.any():
                break
            loops=_boundary_loops(mesh.faces[mask])
            if len(loops)!=count+1:
                break
            rings=[]
            areas=[]
            for loop in loops:
                p=np.delete(mesh.vertices[loop],i,axis=1)
                x,y=p.T
                areas.append(abs(x@np.roll(y,-1)-y@np.roll(x,-1)))
            for j,loop in enumerate(loops):
                if j==int(np.argmax(areas)) or len(loop)<12:
                    continue
                p=np.delete(mesh.vertices[loop],i,axis=1)
                x,y,r=_circle2d(*p.T)
                if np.max(abs(np.linalg.norm(p-[x,y],axis=1)-r))<.001:
                    rings.append([x,y,r])
            if len(rings)!=count:
                break
            ends.append(np.asarray(rings))
        if len(ends)!=2:
            continue
        d=np.linalg.norm(ends[0][:,None,:]-ends[1][None,:,:],axis=2)
        left,right=linear_sum_assignment(d)
        if d[left,right].max()>.001:
            continue
        return [dict(axis=i,center=[float(x),float(y)],radius=float(r))
                for x,y,r in (ends[0][left]+ends[1][right])*.5]


def infer(mesh):
    m,span,frame = _frame(mesh)
    outer,inner = _planes(m,span)
    r = _rim_radius(outer,span)
    spec = dict(stock_mm=span.tolist(),world_to_local=frame.tolist(),outer_round_mm=r)
    if not r:
        feature = _pocket(m,span,outer,inner)
        if feature:
            spec['pocket']=feature
            return spec, ['cut','cut_then_floor_round','rounded_tool_then_cut','cut_then_mouth_round'] if feature['round_mm'] else ['cut']
    # Drilling through a notch can leave an arc open to the outside.
    # Test for its remaining profile before inferring a plain notch from genus.
    if r and m.euler_number in (0,2) and 3<=len(inner)<=6:
        # Ignore a plane supported by just one extremely narrow chord on a bore.
        broad = [q for q in inner if min(np.delete(np.ptp(q[2],axis=0),q[0]))>.03*min(span)]
        notch = _notch(span,broad)
        if notch:
            bore=_bore(m,span,outer,notch)
            if bore:
                spec.update(notch=notch,bore=bore)
                return spec,['round_then_cut_then_drill','round_then_drill_then_cut','cut_then_round_then_drill']
    if r and m.euler_number==2:
        notch = _notch(span,inner)
        if notch:
            spec['notch']=notch
            return spec,['round_then_cut','cut_then_round_all','cut']
    if r and -14<=m.euler_number<=-2:
        holes=_parallel_bores(m,span,1-int(m.euler_number)//2)
        if holes:
            spec['bores']=holes
            return spec,['round_then_cut','cut_then_round_outer','cut_then_round_all','cut']
    if r and m.euler_number==0 and len(inner)<=2:
        bore=_bore(m,span,outer)
        if bore:
            spec['bore']=bore
            return spec,['round_then_cut','cut_then_round_outer','cut_then_round_all','cut']
    # A hole running into an edge round has no complete rim on either
    # end plane. Recover its axis from the wall after trying the rim fitters.
    if r and -14<=m.euler_number<=0 and m.euler_number%2==0:
        from .wall_bore import through_bores
        hits=through_bores(m,1-int(m.euler_number)//2)
        if hits:
            spec['bores']=hits
            spec['bore_evidence']='inward_cylinder_walls'
            return spec,['round_then_cut','cut_then_round_outer','cut_then_round_all','cut']
    raise ValueError('Unrecognized support or feature structure. Keep existing reconstruction.')


def _cylinder(data, start, length):
    i=data['axis']
    c=np.zeros(3)
    c[i]=start
    c[[j for j in range(3) if j!=i]]=data['center']
    return cq.Solid.makeCylinder(data['radius'],length,tuple(c),tuple(np.eye(3)[i]))


def replay(spec,order):
    """Regenerate the actual BRep from the recovered dimensions and editable operation list."""
    span=np.array(spec['stock_mm'])
    stock=cq.Solid.makeBox(*span)
    r=spec['outer_round_mm']
    if 'pocket' in spec:
        p=spec['pocket']
        i=p['axis']
        floor=p['floor']
        h=span[i]+1 if p['outward']>0 else -1.
        a,b=sorted([floor,h])
        opening=p['opening']
        if opening['kind']=='circular':
            tool=_cylinder(dict(axis=i,**opening),a,b-a)
        else:
            lo=np.insert(opening['low'],i,a)
            hi=np.insert(opening['high'],i,b)
            tool=cq.Solid.makeBox(*(hi-lo),tuple(lo))
        def loop(s,t):
            return [e for e in s.Edges() if all(abs(v.toTuple()[i]-t)<.00005 for v in e.Vertices())
                    and all(.0001<e.Center().toTuple()[j]<span[j]-.0001 for j in range(3) if j!=i)]
        if order=='rounded_tool_then_cut':
            tool=tool.fillet(p['round_mm'],loop(tool,floor))
        result=stock.cut(tool).Solids()[0]
        if order in ('cut_then_floor_round','cut_then_mouth_round'):
            level=floor if order=='cut_then_floor_round' else (span[i] if h>0 else 0.)
            result=result.fillet(p['round_mm'],loop(result,level))
    else:
        if 'notch' in spec:
            a=spec['notch']['low']
            tool=cq.Solid.makeBox(*(np.array(spec['notch']['high'])-a),tuple(a))
        elif 'bores' in spec:
            tools=[_cylinder(b,-1.,span[b['axis']]+2.) for b in spec['bores']]
            tool=cq.Compound.makeCompound(tools)
        else:
            b=spec['bore']
            tool=_cylinder(b,-1.,span[b['axis']]+2.)
        if order.startswith('round_then_'):
            stock=stock.fillet(r,stock.Edges())
        drill=None
        if 'notch' in spec and 'bore' in spec:
            b=spec['bore']
            drill=_cylinder(b,-1.,span[b['axis']]+2.)
            if order=='round_then_drill_then_cut':
                stock=stock.cut(drill).Solids()[0]
        result=stock.cut(tool).Solids()[0]
        if order in ('cut_then_round_all','cut_then_round_outer','cut_then_round_then_drill'):
            edges=result.Edges()
            if order=='cut_then_round_outer':
                edges=[e for e in edges if sum(min(abs(x),abs(x-span[j]))<1.e-5
                                              for j,x in enumerate(e.Center().toTuple()))>=2]
            result=result.fillet(r,edges)
        if drill is not None and order!='round_then_drill_then_cut':
            result=result.cut(drill).Solids()[0]
    if not result.isValid() or len(result.Solids())!=1:
        raise ValueError('Construction did not regenerate one valid solid')
    inverse=np.linalg.inv(np.asarray(spec['world_to_local']))
    from OCP.gp import gp_Trsf
    transform=gp_Trsf()
    transform.SetValues(*inverse[:3,:].ravel().tolist())
    return result.transformShape(cq.Matrix(transform))


def search(mesh, tolerance=.1):
    if not np.isfinite(tolerance) or tolerance<=0:
        raise ValueError('A finite positive tolerance is required')
    spec,orders=infer(mesh)
    source=DistanceIndex(mesh.vertices,mesh.faces)
    samples=np.vstack((mesh.vertices,mesh.triangles_center,mesh.vertices[mesh.edges_unique].mean(axis=1)))
    rows=[]
    valid=[]
    for order in orders:
        row={'order':order}
        rows.append(row)
        try:
            solid=replay(spec,order)
            v,f,_=tessellate(solid.wrapped,min(.002,tolerance/10),.12)
            fw=DistanceIndex(v,f).query(samples)[0]
            rev=source.query(np.vstack([v,v[f].mean(1)]))[0]
            peak=float(max(fw.max(),rev.max()))
            row.update(faces=len(solid.Faces()),mesh_to_candidate_mm=float(fw.max()),
                       candidate_to_mesh_mm=float(rev.max()),worst_mm=peak)
            if peak<=tolerance:
                valid.append((peak,order,solid))
        # An impossible round on one operation order must not discard a
        # previously verified alternative (or interrupt other fitters).
        except (ValueError,RuntimeError,IndexError,StdFail_NotDone) as error:
            row['rejected']=str(error)
    if not valid:
        raise ValueError('No supported history within tolerance. Keep existing reconstruction.')
    valid.sort(key=lambda q:q[0])
    limit=valid[0][0]+min(tolerance*.05,.003)
    ties=[item[1] for item in valid if item[0]<=limit]
    chosen=min((item for item in valid if item[1] in ties),
               key=lambda item:(len(item[2].Faces()),orders.index(item[1])))[1]
    report=dict(parameters=spec,candidates=rows,selected=chosen,
                tied_within_sampling_margin=ties,order_distinguishable=len(ties)==1 and len(valid)<len(orders)
                and all('worst_mm' in q for q in rows) and len(orders)>1,
                interpretation='Best tested geometry. The original design history is not known.')
    return next(item[2] for item in valid if item[1]==chosen),report


def convert(source,output,tolerance=.1,samples=1500):
    source,output=Path(source),Path(output)
    sidecar=output.with_suffix('.construction.json')
    if output.exists() or sidecar.exists():
        raise FileExistsError('Choose fresh STEP and history paths')
    mesh=trimesh.load(source,force='mesh')
    solid,report=search(mesh,tolerance)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        path=Path(folder)/'trial.step'
        if not write_step(solid.wrapped,str(path),tolerance=1.e-7):
            raise ValueError('STEP export failed')
        from .shared_trim import verified_step
        path,report['reconciled_edges']=verified_step(path)
        from .curve_exchange import compatible_step
        path,report['bounded_hyperbolas']=compatible_step(path)
        imported=[]
        checks=validate(source,path,tolerance,samples,shape_observer=imported.append,reverse_budget=max(10000,samples+3000),
                        upstream={'faces_fallback':0,'producer':'Constructive replay uses only modeled operations'})
        audit=step_audit(path,shape=imported[0])
        flags=checks['acceptance']
        if not (audit['solids']==audit['shells']==1 and audit['exact_curve_on_surface_valid']
                and audit['free_boundary_edges']==audit['nonmanifold_or_invalid_edge_uses']==0
                and flags['source_topology_preserved'] and flags['sampled_fidelity_within_target']
                and flags['valid_complete_solid']):
            raise ValueError('STEP readback failed an independent check')
        checks['step']=output.name
        checks['source']=source.name
        report.update(readback=checks,topology=audit)
        blob=json.dumps(report,indent=2)
        with output.open('xb') as f:
            f.write(path.read_bytes())
        with sidecar.open('x') as f:
            f.write(blob)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--tolerance',type=float,default=.1)
    q=convert(**vars(parser.parse_args()))
    print(q['selected'],q['topology']['faces'],q['tied_within_sampling_margin'])
