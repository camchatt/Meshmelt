"""Fit periodic B-spline strips through measured mesh sections."""
import numpy as np
from scipy import sparse
from scipy.interpolate import BSpline
from scipy.spatial import cKDTree

from OCP.BRep import BRep_Tool
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeSolid, BRepBuilderAPI_MakeWire,
    BRepBuilderAPI_Sewing, BRepBuilderAPI_Transform,
)
from OCP.BRepLib import BRepLib
from OCP.TopAbs import TopAbs_SHELL, TopAbs_VERTEX
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Trsf

from mesh2cad.freeform import BSplineSurf, _knots, to_occ
from .occ_tools import edges_of, solid_checks


def section_frame(mesh, axis, reference, center):
    x = reference - axis * (reference @ axis)
    x /= np.linalg.norm(x)
    frame = np.column_stack((x, np.cross(axis, x), axis))
    local = mesh.copy()
    local.vertices = (mesh.vertices - center) @ frame
    return local, frame


def world_shape(shape, frame, center):
    transform = gp_Trsf()
    transform.SetValues(*np.column_stack((frame, center)).ravel())
    return BRepBuilderAPI_Transform(shape, transform, True).Shape()


def principal_axes(mesh):
    return np.linalg.eigh(np.cov(mesh.triangles_center.T, aweights=mesh.area_faces))[1]


def close_strips(patches, closures):
    """Build caps directly on the same edges as the fitted strips."""
    sewing = BRepBuilderAPI_Sewing(1e-6)
    for index, patch in enumerate(patches):
        surface = to_occ(patch)
        for start, end in ((0., .5), (.5, 1.)):
            face_maker = BRepBuilderAPI_MakeFace(surface, start, end, 0., 1., 1e-7)
            if not face_maker.IsDone():
                raise ValueError("Could not make a section strip face.")
            face = face_maker.Face()
            sewing.Add(face)
            for strip, height, edges in closures:
                if index != strip:
                    continue
                for edge in edges_of(face):
                    vertices = TopExp_Explorer(edge, TopAbs_VERTEX)
                    heights = []
                    while vertices.More():
                        heights.append(BRep_Tool.Pnt_s(TopoDS.Vertex_s(vertices.Current())).Z())
                        vertices.Next()
                    if len(heights) == 2 and max(abs(z - height) for z in heights) < 1e-7:
                        edges.append(edge)
    for _, _, edges in closures:
        if len(edges) != 2:
            raise ValueError("Could not isolate the two edges of a planar closure.")
        wire = BRepBuilderAPI_MakeWire()
        for edge in edges:
            wire.Add(edge)
        cap = BRepBuilderAPI_MakeFace(wire.Wire(), True)
        if not cap.IsDone():
            raise ValueError("Could not build the planar closure.")
        sewing.Add(cap.Face())
    sewing.Perform()
    shell = sewing.SewedShape()
    if shell.IsNull() or shell.ShapeType() != TopAbs_SHELL or sewing.NbFreeEdges():
        raise ValueError("The fitted strips did not sew into one closed shell.")
    solid = BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(shell)).Solid()
    if not BRepLib.OrientClosedSolid_s(solid) or not solid_checks(solid)["closed_solid"]:
        raise ValueError("The fitted shell is not a valid closed solid.")
    return solid


def axial_loft(source, axes, target):
    """Fit a solid swept through parallel, single-loop sections."""
    origin = source.center_mass
    major, middle, minor = axes[:, 2], axes[:, 1], axes[:, 0]
    directions = [major]
    for tilt in (.08, .16):
        directions.extend(major + tilt * (i * middle + j * minor)
                          for i, j in ((1, 0), (-1, 0), (0, 1), (0, -1),
                                       (1, 1), (1, -1), (-1, 1), (-1, -1)))
    for direction in directions:
        axis = direction / np.linalg.norm(direction)
        mesh, frame = section_frame(source, axis, middle, origin)
        minimum, maximum = mesh.bounds[:, 2]
        span = maximum - minimum
        inset = min(.00024 * span, .4 * target)
        lower, upper = minimum + inset, maximum - inset
        period = upper - lower
        test_heights = lower + period * (.5 - .5 * np.cos(np.linspace(0, np.pi, 41)))
        cuts = mesh.section_multiplane([0, 0, 0], [0, 0, 1], test_heights)
        if all(cut is not None and len(cut.discrete) == 1 for cut in cuts):
            try:
                return fit_axial_sections(mesh, frame, origin, lower, upper, target)
            except ValueError:
                continue
    raise ValueError("Could not find a continuous single-loop section axis.")


def fit_axial_sections(mesh, frame, origin, lower, upper, target):
    period = upper - lower
    count=640
    phi=np.arange(count//2)/(count//2)
    fraction=.5-.5*np.cos(np.pi*phi)
    uv=np.arange(count)/count

    def loop(z):
        section=mesh.section([0,0,1],[0,0,float(z)])
        if section is None or len(section.discrete)!=1:
            raise ValueError("The source does not have one contour at z="+str(z))
        ring=section.discrete[0]
        return ring

    def length(points):
        return np.r_[0,np.cumsum(np.linalg.norm(np.diff(points,axis=0),axis=1))]

    def interpolate(points, ratio):
        distances=length(points)
        return np.column_stack([np.interp(ratio*distances[-1],distances,x) for x in points.T])

    def correspondence(zs):
        result=[]
        rings=[]
        sense=np.array([1.,0.])
        for z in zs:
            ring=loop(z)
            rings.append(ring)
            u=interpolate(ring,np.arange(160)/160)[:,:2]
            u-=u.mean(0)
            _,vec=np.linalg.eigh(u.T@u)
            axis=vec[:,-1]
            axis*=np.sign(axis@sense)
            sense=axis
            polygon=ring[:-1]
            q=np.roll(polygon,-1,axis=0)
            if np.sum(polygon[:,0]*q[:,1]-polygon[:,1]*q[:,0])<0:
                polygon=polygon[::-1]
            dot=polygon[:,:2]@axis
            left=np.argmin(dot);right=np.argmax(dot)
            arc=np.roll(polygon,-left,axis=0)
            divide=(right-left)%len(polygon)
            one=arc[:divide+1]
            two=np.vstack((arc[divide:],arc[0]))
            result.append(np.vstack((interpolate(one,fraction),interpolate(two,fraction))))
        return np.array(result),rings

    def fit(sections, heights, n, m):
        uknots=np.arange(-3.,n+4)/n
        angle=BSpline.design_matrix(uv,uknots,3).tocoo()
        basis=sparse.csr_matrix((angle.data,(angle.row,angle.col%n)),shape=(len(uv),n)).toarray()
        k=.5-.5*np.cos(np.linspace(0,np.pi,m-2))
        vknots=np.r_[[0.] * 3,k,[1.] * 3]
        vv=(heights-lower)/period
        hb=BSpline.design_matrix(vv,vknots,3).toarray()
        target=sections[:,:,:2]-mesh.bounds.mean(0)[:2]
        ring_ctrl=np.einsum("ij,vjk->vik",np.linalg.pinv(basis),target)
        poles=np.zeros((n,m,3))
        poles[:,:,2]=lower+period*np.convolve(vknots[1:-1],np.ones(3)/3,mode="valid")
        poles[:,0,:2]=ring_ctrl[0]
        poles[:,-1,:2]=ring_ctrl[-1]
        remaining=ring_ctrl-hb[:,:1,None]*ring_ctrl[0]-hb[:,-1:,None]*ring_ctrl[-1]
        poles[:,1:-1,:2]=np.einsum("jv,vik->ijk",np.linalg.pinv(hb[:,1:-1]),remaining)
        poles[:,:,:2]+=mesh.bounds.mean(0)[:2]
        spline=BSpline(uknots,poles[np.arange(n+3)%n],3,axis=0).insert_knot(0.,3).insert_knot(1.,3)
        first=np.searchsorted(spline.t,0)
        last=np.searchsorted(spline.t,1,side="right")
        return BSplineSurf(spline.c[first:last-4],spline.t[first:last],vknots,3)

    def section_gap(patch, height, reference):
        v=(height-lower)/period
        u=np.arange(1024)/1024
        u_basis=BSpline.design_matrix(u,patch.ku,3).toarray()
        v_basis=BSpline.design_matrix([v],patch.kv,3).toarray()[0]
        sample=u_basis @ np.einsum("uvk,v->uk",patch.ctrl,v_basis)
        sample=np.vstack((sample,sample[0]))
        def points_to_segments(points,curve):
            p=curve[:-1];d=np.diff(curve,axis=0)
            denom=np.maximum(np.sum(d*d,axis=1),1e-18)
            errors=[]
            for g in np.array_split(points,max(1,int(np.ceil(len(points)/64)))):
                diff=g[:,None,:]-p
                scale=(np.einsum("bki,ki->bk",diff,d)/denom).clip(0,1)
                distances=np.sum((diff-scale[:,:,None]*d)**2,axis=2)
                errors.extend(np.sqrt(np.min(distances,axis=1)))
            return errors
        return points_to_segments(sample[:-1],reference)+points_to_segments(reference[:-1],sample)

    train_z=lower+period*(.5-.5*np.cos(np.linspace(0,np.pi,134)))
    ends = period * np.linspace(.0002, .014, 7)
    check_z = np.sort(np.r_[np.linspace(lower,upper,31),lower+ends,upper-ends])
    train,_=correspondence(train_z)
    hold=[loop(z) for z in check_z]
    best=None
    for n,m in ((40,30),(64,36),(80,48),(112,56)):
        patch=fit(train,train_z,n,m)
        gaps=np.concatenate([section_gap(patch,z,r) for z,r in zip(check_z,hold)])
        err=np.percentile(gaps,[95,99,100])
        if best is None or err[1]<best[0][1]:
            best=(err,patch)
        if err[1] < .35 * target and err[2] < .8 * target:
            break
    err,patch=best
    shape = close_strips([patch], [(0, lower, []), (0, upper, [])])
    return world_shape(shape, frame, origin), {
        "strategy": "axial_section_loft",
        "section_axis": frame[:, 2].tolist(),
        "spline_faces": 2,
        "section_p95_p99_max_mm": err.tolist(),
    }


def radial_vessel(source, target, *, ordered_cavity=False):
    """Fit inner wall, rolled rim and outer wall through radial sections."""
    # Find a supported base plane among the largest triangles. Refit its
    # normal from the other parallel faces to reduce float STL noise.
    largest = np.argsort(source.area_faces)[-24:][::-1]
    normals = source.face_normals
    vertices = source.vertices
    best = None
    for index in largest:
        direction = -normals[index]
        heights = (vertices - source.center_mass) @ direction
        span = np.ptp(heights)
        base = (normals @ direction < -.99999) & (
            ((source.triangles_center - source.center_mass) @ direction) < heights.min() + span * .0001)
        area = float(source.area_faces[base].sum())
        if area > .008 * source.area and (best is None or area > best[0]):
            best = area, base
    if best is None:
        raise ValueError("No supported flat base for radial sections.")
    base = best[1]
    weights = source.area_faces[base]
    axis = np.average(-normals[base], axis=0, weights=weights)
    axis /= np.linalg.norm(axis)
    center = np.average(source.triangles_center[base], axis=0, weights=weights)
    # The radial phase should not depend on nearly tied in-plane eigenvectors.
    reference = np.eye(3)[:, np.argmin(abs(axis))]
    center[abs(center) < source.scale * 1e-12] = 0.
    mesh, frame = section_frame(source, axis, reference, center)
    span = np.ptp(mesh.vertices[:, 2])
    epsilon = max(1e-6, span * .00002)
    return fit_radial_sections(mesh, frame, center, span, epsilon, target, ordered_cavity=ordered_cavity)


def fit_radial_sections(mesh, frame, center, span, height_epsilon, target, *, ordered_cavity=False):
    base_height, upper = mesh.bounds[:, 2]
    shoulder = upper - .0093 * span
    phase = (np.arange(288) + .213) / 288
    def positive_profile(theta):
        direction=np.array([np.cos(theta),np.sin(theta),0])
        path=mesh.section(np.cross([0,0,1],direction),[0,0,0])
        if path is None or len(path.discrete)!=1:
            raise ValueError("A radial plane did not have a single closed source contour.")
        raw=path.discrete[0]
        rz=np.column_stack((raw@direction,raw[:,2]))[:-1]
        entering=np.flatnonzero((rz[:,0]<=0)&(np.roll(rz[:,0],-1)>0))
        if len(entering)!=1:
            raise ValueError("Unexpected axis crossings in a source radial profile.")
        p=np.roll(rz,-int(entering[0]),axis=0)
        ending=np.flatnonzero(p[1:,0]<=0)[0]+1
        a=p[0]+(-p[0,0]/(p[1,0]-p[0,0]))*(p[1]-p[0])
        b=p[ending]+(-p[ending,0]/(p[ending-1,0]-p[ending,0]))*(p[ending-1]-p[ending])
        positive=np.vstack((a,p[1:ending],b))
        if a[1]>b[1]:
            positive=positive[::-1]
        return positive

    def split_at_rim(profile):
        rises = np.flatnonzero(profile[:,1] > profile[0,1] + height_epsilon)
        floor = np.flatnonzero(abs(profile[:,1] - profile[-1,1]) > height_epsilon)
        if not len(rises) or not len(floor):
            raise ValueError("The radial contour does not rise above its base and floor.")
        outside, inside = int(rises[0]) - 1, int(floor[-1]) + 1
        body=profile[outside:inside+1].copy()
        body[0,1] = 0.
        body[-1,1] = floor_height if floor_height is not None else profile[-1,1]
        crown=np.flatnonzero(body[:,1]>shoulder)
        if not len(crown) or crown[0] == 0 or crown[-1] == len(body) - 1:
            raise ValueError("The rim is below the measured cut level.")
        i,j=crown[[0,-1]]
        def cross(a,b):
            return a+(shoulder-a[1])/(b[1]-a[1])*(b-a)
        begin,end=cross(body[i-1],body[i]),cross(body[j],body[j+1])
        return (np.vstack((body[:i],begin)),np.vstack((begin,body[i:j+1],end)),np.vstack((end,body[j+1:])))

    def sampling(profile,parameters):
        arc=np.r_[0.,np.cumsum(np.linalg.norm(np.diff(profile,axis=0),axis=1))]
        # Drop repeated endpoints in sections along shared mesh edges.
        keep=np.r_[True,np.diff(arc)>1e-11]
        return np.column_stack([np.interp(parameters*arc[-1],arc[keep],x[keep]) for x in profile.T])

    def train(params):
        paths=[]
        for t in params:
            a=t*2*np.pi
            radial=positive_profile(a)
            parts=split_at_rim(radial)
            paths.append(parts)
        return list(zip(*paths))

    floor_height = None
    probe = train((np.arange(12) + .291) / 12)
    floors = np.array([profile[-1,1] for profile in probe[-1]])
    if np.ptp(floors) > height_epsilon or floors.min() < base_height + 4*height_epsilon:
        raise ValueError("No supported planar cavity floor.")
    floor_height = float(np.median(floors))
    training=train(phase)
    test_phase=(np.arange(73)+.539)/73
    hold=train(test_phase)

    def fit_strip(profiles,n,m,flat_weight):
        # Periodic around the vase; across its profile each adjacent strip
        # uses the very same endpoint constraints.
        angles=phase*2*np.pi
        points=np.linspace(0,1,205)
        measured=np.asarray([sampling(p,points) for p in profiles])
        x,y=np.cos(angles),np.sin(angles)
        field=np.stack((measured[:,:,0]*x[:,None],measured[:,:,0]*y[:,None],measured[:,:,1]),axis=-1)
        angular=np.arange(-3.,n+4)/n
        A0=BSpline.design_matrix(phase,angular,3).tocoo()
        A=sparse.csr_matrix((A0.data,(A0.row,A0.col%n)),shape=(len(phase),n)).toarray()
        # All strips use the same angular design, giving exactly coincident rails.
        values=np.einsum("ij,jvk->ivk",np.linalg.pinv(A),field)
        kv=_knots(m)
        design=BSpline.design_matrix(points,kv,3).toarray()
        controls=np.empty((n,m,3))
        controls[:,0]=values[:,0];controls[:,-1]=values[:,-1]
        rhs=values-design[:,0][None,:,None]*values[:,:1]-design[:,-1][None,:,None]*values[:,-1:]
        regularizer=np.diff(np.eye(m-2),n=2,axis=0)*flat_weight
        solve=np.linalg.pinv(np.vstack((design[:,1:-1],regularizer)))
        tail=np.zeros((n,len(regularizer),3))
        controls[:,1:-1]=np.einsum("wv,nvk->nwk",solve,np.concatenate((rhs,tail),axis=1))
        sp=BSpline(angular,controls[np.arange(n+3)%n],3,axis=0).insert_knot(0.,3).insert_knot(1.,3)
        i=np.searchsorted(sp.t,0.);j=np.searchsorted(sp.t,1.,side="right")
        return BSplineSurf(sp.c[i:j-4],sp.t[i:j],kv,3)

    def profile_error(patches,profiles):
        errors=[]
        vv=np.linspace(0,1,385)
        for surface,strip in zip(patches,profiles):
            aa=BSpline.design_matrix(test_phase,surface.ku,3).toarray()
            bb=BSpline.design_matrix(vv,surface.kv,3).toarray()
            values=np.einsum("au,uvk,bv->abk",aa,surface.ctrl,bb,optimize=True)
            for i,(fitted,section) in enumerate(zip(values,strip)):
                a=test_phase[i]*2*np.pi
                rz=np.c_[fitted[:,0]*np.cos(a)+fitted[:,1]*np.sin(a),fitted[:,2]]
                orig=sampling(section,np.linspace(0,1,650))
                errors.extend(cKDTree(orig).query(rz)[0])
                errors.extend(cKDTree(rz).query(orig)[0])
        return np.percentile(errors,[95,99,100]).tolist()
    if ordered_cavity:
        from .ordered_cavity import ordered_wall
        # Keep the fine periodic exterior and lip of the section reconstruction.
        # The ordered interior joins the same lip rail and a separate planar floor.
        n, wall, rim = 120, 120, 36
        patches = [fit_strip(training[0], n, wall, .018), fit_strip(training[1], n, rim, .018),
                   ordered_wall(training[2], training[0], phase, n, floor_height, shoulder,
                                span, height_epsilon, target)]
        shape = close_strips(patches, [(0, 0., []), (2, floor_height, [])])
        errors = profile_error(patches[:2], hold[:2])
    else:
        best = None
        for n, wall, rim in ((72, 75, 24), (96, 95, 30), (120, 120, 36)):
            patches = [fit_strip(sections, n, size, .018)
                       for sections, size in zip(training, (wall, rim, wall))]
            errors = profile_error(patches, hold)
            try:
                shape = close_strips(patches, [(0, 0., []), (2, floor_height, [])])
            except (ValueError, RuntimeError):
                continue
            if best is None or errors[1] < best[0][1]:
                best = errors, shape
            if errors[1] < .26 * target and errors[2] < target:
                break
        if best is None:
            raise ValueError("Could not sew the fitted radial sections.")
        errors, shape = best
    if not (np.array_equal(frame, np.eye(3)) and not center.any()):
        shape = world_shape(shape, frame, center)
    return shape, {
        "strategy": "radial_section_vessel",
        "section_axis": frame[:, 2].tolist(),
        "spline_faces": 6,
        "exterior_and_rim_section_p95_p99_max_mm" if ordered_cavity else "section_p95_p99_max_mm": errors,
        "ordered_cavity": ordered_cavity,
    }
