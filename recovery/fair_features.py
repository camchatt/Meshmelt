"""Source-evidenced local underside recesses, separate from broad fair supports."""
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.optimize import lsq_linear
from scipy import sparse
from .fair_regions import _basis,_product
from mesh2cad.freeform import _smoother


# This bounded mechanical-wall detector has an explicit 0.1 mm admission
# resolution, separate from the user's approximation target. Existing absolute
# area/height bounds limit its scope; it is not a universal feature certificate.
FEATURE_ADMISSION_RESOLUTION_MM = .1


def detect_recesses(mesh,layer_profiles,target):
    """Detect source walls independently of the requested surface-fit tolerance.

    ``target`` remains in the call signature for compatibility; it never controls
    whether source-supported sharp walls are retained.
    """
    resolution=FEATURE_ADMISSION_RESOLUTION_MM
    n=mesh.face_normals;a=mesh.face_adjacency;area=mesh.area_faces
    span=np.ptp(mesh.vertices,axis=0);mask=(abs(n[:,0])>.8)&(abs(n[:,1])<.4)
    ok=mask[a].all(1);_,labels=connected_components(coo_matrix((np.ones(ok.sum()),(a[ok,0],a[ok,1])),shape=(len(n),len(n))),directed=False)
    areas=np.bincount(labels,weights=area*mask);records=[];xlo=layer_profiles[0][0,0];xhi=layer_profiles[-1][0,0]
    for label in np.flatnonzero(areas>max(1.,span[1]*resolution)):
        fs=np.flatnonzero((labels==label)&mask);v=mesh.vertices[np.unique(mesh.faces[fs])];lo,hi=v.min(0),v.max(0);size=hi-lo
        if lo[0]<xlo+.02*(xhi-xlo) or hi[0]>xhi-.02*(xhi-xlo):continue
        if size[0]>max(2.,span[0]*.01) or size[1]<span[1]*.1 or size[2]<max(.4,resolution*5):continue
        records.append({'bounds_mm':[lo.tolist(),hi.tolist()],'source_triangles':len(fs),'source_face_ids':fs.tolist(),'area_mm2':float(areas[label]),'normal_evidence':'connected steep longitudinal wall; |nx|>.8 and |ny|<.4; tall compared with tessellation steps'})
    merged=[]
    for record in records:
        lo,hi=np.array(record['bounds_mm']);match=None
        for other in merged:
            a,b=np.array(other['bounds_mm']);overlap=max(0.,min(hi[1],b[1])-max(lo[1],a[1]));gap=max(0.,max(lo[0],a[0])-min(hi[0],b[0]))
            if overlap>.7*min(hi[1]-lo[1],b[1]-a[1]) and gap<max(2.,span[0]*.01):match=other;break
        if match is None:merged.append(record)
        else:
            a,b=np.array(match['bounds_mm']);match['bounds_mm']=[np.minimum(a,lo).tolist(),np.maximum(b,hi).tolist()];match['source_face_ids']+=record['source_face_ids'];match['source_triangles']+=record['source_triangles'];match['area_mm2']+=record['area_mm2']
    return merged


def _heights(mesh,x,ys):
    section=mesh.section([1,0,0],[float(x),0,0])
    if section is None:raise ValueError('Missing local feature section')
    ps=sorted(section.discrete,key=lambda p:p[:,2].mean())
    if len(ps)!=2:raise ValueError('Local feature is not on a separated upper layer')
    p=ps[-1];a=p[:-1];b=p[1:];values=[];ambiguous=0
    for y in ys:
        mask=((a[:,1]-y)*(b[:,1]-y)<=0)&(abs(b[:,1]-a[:,1])>1e-12)
        z=a[mask,2]+(y-a[mask,1])/(b[mask,1]-a[mask,1])*(b[mask,2]-a[mask,2]);z=np.unique(np.round(z,10))
        if len(z)<2:raise ValueError('Feature ray left upper footprint')
        if len(z)>2:ambiguous+=1
        values.append(float(z.min()))
    return np.array(values),ambiguous


def fit_recess(mesh,background,evidence):
    from OCP.gp import gp_Pnt
    lo,hi=np.array(evidence['bounds_mm']);marginx=max(.15,(hi[0]-lo[0])*.6);marginy=max(.5,(hi[1]-lo[1])*.04);xa,xb=lo[0]-marginx,hi[0]+marginx;ya,yb=lo[1]-marginy,hi[1]+marginy
    patch=background.Copy();patch.Segment(float(xa),float(xb),float(ya),float(yb));patch.IncreaseDegree(3,3)
    for u in np.linspace(xa,xb,18)[1:-1]:patch.InsertUKnot(float(u),1,1e-10,False)
    for v in np.linspace(ya,yb,26)[1:-1]:patch.InsertVKnot(float(v),1,1e-10,False)
    ku=np.array([patch.UKnot(i) for i in range(1,patch.NbUKnots()+1)]);ku=np.repeat(ku,[patch.UMultiplicity(i) for i in range(1,patch.NbUKnots()+1)]);kv=np.array([patch.VKnot(i) for i in range(1,patch.NbVKnots()+1)]);kv=np.repeat(kv,[patch.VMultiplicity(i) for i in range(1,patch.NbVKnots()+1)])
    xs=np.linspace(xa,xb,101);ys=np.linspace(ya,yb,101);left,al=_heights(mesh,xa,ys);right,ar=_heights(mesh,xb,ys);data=[];ambiguous=al+ar
    for x in xs:
        z,amb=_heights(mesh,x,ys);ambiguous+=amb;baseline=left+(right-left)*(x-xa)/(xb-xa);data.append(np.maximum(0,z-baseline))
    depth=np.asarray(data);xx,yy=np.meshgrid(xs,ys,indexing='ij');a=_product(_basis(xx.ravel(),ku,3),_basis(yy.ravel(),kv,3));shape=(patch.NbUPoles(),patch.NbVPoles());interior=np.zeros(shape,bool);interior[3:-3,3:-3]=True;ids=np.flatnonzero(interior.ravel());s=_smoother(*shape)[:,ids];matrix=sparse.vstack([a[:,ids]/np.sqrt(depth.size),s*.0003]);rhs=np.r_[depth.ravel()/np.sqrt(depth.size),np.zeros(s.shape[0])];result=lsq_linear(matrix,rhs,bounds=(0,float(depth.max())),tol=1e-9,lsmr_tol=1e-10,max_iter=200)
    if not result.success:raise ValueError('Local recess fit did not converge')
    delta=np.zeros(np.prod(shape));delta[ids]=result.x;delta=delta.reshape(shape)
    for i in range(shape[0]):
        for j in range(shape[1]):
            p=patch.Pole(i+1,j+1);patch.SetPole(i+1,j+1,gp_Pnt(p.X(),p.Y(),p.Z()+float(delta[i,j])))
    fitted=a@delta.ravel();error=fitted-depth.ravel();peak=float(depth.max())
    if peak<.4:raise ValueError('Steep patch does not establish a material-removing recess')
    boundary_error=0.
    for x,y in list(zip(np.linspace(xa,xb,21),np.full(21,ya)))+list(zip(np.linspace(xa,xb,21),np.full(21,yb)))+list(zip(np.full(21,xa),np.linspace(ya,yb,21)))+list(zip(np.full(21,xb),np.linspace(ya,yb,21))):boundary_error=max(boundary_error,patch.Value(float(x),float(y)).Distance(background.Value(float(x),float(y))))
    if boundary_error>1e-8:raise ValueError('Local recess does not share its background boundary exactly')
    report={**evidence,'operation':'separate material-removing underside patch; positive depth measured against neighboring source sections','patch_bounds_mm':[[xa,ya],[xb,yb]],'poles':list(shape),'pole_count':int(np.prod(shape)),'source_peak_depth_mm':peak,'fitted_peak_depth_mm':float(fitted.max()),'depth_residual_mm':{'rms':float(np.sqrt(np.mean(error**2))),'p95':float(np.quantile(abs(error),.95)),'max':float(max(abs(error)))},'shared_boundary_max_mm':boundary_error,'shared_boundary_continuity':'C2: outer three control rows/columns have exactly zero displacement','ambiguous_source_rays':ambiguous,'ambiguous_ray_policy':'retain the first upper-layer boundary; extra internal intersections remain a measured limitation','complete_source_comparison_required':True}
    return patch,(xa,ya,xb,yb),report


def recess_tool(mesh,evidence):
    """A local negative solid with a source-detected sharp transverse end wall.

    The narrow recess is sampled separately from the broad fair support. A
    detected jump is represented by a vertical boundary, never a C2 blend.
    """
    from .fair_regions import fit_regions
    from .fair_layered import graph_solid,_curve2d
    from scipy.interpolate import BSpline
    lo,hi=np.asarray(evidence['bounds_mm']);dx=hi[0]-lo[0];dy=hi[1]-lo[1]
    xa,xb=lo[0]-max(.15,dx*.6),hi[0]+max(.15,dx*.6)
    ya,yb=lo[1]-max(.5,dy*.04),hi[1]+max(.5,dy*.04)
    xs=np.linspace(xa,xb,101);ys=np.linspace(ya,yb,241)
    l,_=_heights(mesh,xa,ys);r,_=_heights(mesh,xb,ys);values=[];ambiguous=0
    for x in xs:
        z,n=_heights(mesh,x,ys);values.append(z);ambiguous+=n
    values=np.array(values);base=l[None,:]+(r-l)[None,:]*(xs[:,None]-xa)/(xb-xa);depth=np.maximum(0,values-base);peak=depth.max(0);delta=np.diff(peak);sharp=[]
    # A jump must dominate the whole observed depth, not merely triangle noise.
    for side in [0,1]:
        ids=np.arange(len(delta)//4) if side==0 else np.arange(3*len(delta)//4,len(delta))
        index=int(ids[np.argmax(delta[ids] if side==0 else -delta[ids])]);jump=float(delta[index] if side==0 else -delta[index])
        if jump>max(.25,float(peak.max())*.25):
            edge=float((ys[index]+ys[index+1])/2);sharp.append({'axis':'y','coordinate_mm':edge,'source_jump_mm':jump})
            if side==0:ya=edge
            else:yb=edge
    xpeak=depth.max(1);xd=np.diff(xpeak)
    for side in [0,1]:
        ids=np.arange(len(xd)//2) if side==0 else np.arange(len(xd)//2,len(xd));index=int(ids[np.argmax(xd[ids] if side==0 else -xd[ids])]);jump=float(xd[index] if side==0 else -xd[index])
        if jump>max(.25,float(xpeak.max())*.25):
            edge=float((xs[index]+xs[index+1])/2);sharp.append({'axis':'x','coordinate_mm':edge,'source_jump_mm':jump})
            if side==0:xa=edge
            else:xb=edge
    xs=np.linspace(xa,xb,101);ys2=np.linspace(ya,yb,181);rows=[];ambiguous=0
    for x in xs:
        z,n=_heights(mesh,x,ys2);ambiguous+=n
        # Use interior one-sided limit at a detected vertical boundary.
        if any(w['axis']=='y' and abs(w['coordinate_mm']-ya)<1e-8 for w in sharp):z[0]=z[1]
        if any(w['axis']=='y' and abs(w['coordinate_mm']-yb)<1e-8 for w in sharp):z[-1]=z[-2]
        rows.extend(np.c_[np.full(len(ys2),x),ys2,z])
    rows=np.array(rows).reshape(len(xs),len(ys2),3)
    if any(w['axis']=='x' and abs(w['coordinate_mm']-xa)<1e-8 for w in sharp):rows[0,:,2]=rows[1,:,2]
    if any(w['axis']=='x' and abs(w['coordinate_mm']-xb)<1e-8 for w in sharp):rows[-1,:,2]=rows[-2,:,2]
    bounds=np.array([[xa,ya],[xb,yb]]);graph,record=fit_regions(rows.reshape(-1,3),bounds,(),(),((xb-xa)/18,(yb-ya)/44),1e-10,False,0.)
    top=graph.to_occ();bottom=top.Copy();lower_max=[]
    for x in np.linspace(xa,xb,17):
        section=mesh.section([1,0,0],[float(x),0,0]);profiles=sorted(section.discrete,key=lambda p:p[:,2].mean())
        if len(profiles)!=2:raise ValueError('Feature floor protection requires separated layers')
        lower_max.append(float(profiles[0][:,2].max()))
    protected_top=max(lower_max);upper_floor=min(float(l.min()),float(r.min()));floor=(protected_top+upper_floor)/2
    if not protected_top<floor<upper_floor:raise ValueError('No positive measured gap for protected recess cutter floor')
    from OCP.gp import gp_Pnt
    for i in range(1,bottom.NbUPoles()+1):
        for j in range(1,bottom.NbVPoles()+1):
            p=bottom.Pole(i,j);bottom.SetPole(i,j,gp_Pnt(p.X(),p.Y(),floor))
    points=np.array([[xa,ya],[xb,ya],[xb,yb],[xa,yb]]);outline=[]
    for a,b in zip(points,np.roll(points,-1,axis=0)):
        outline.append((_curve2d(BSpline([0,0,1,1],np.array([a,b]),1)),False))
    # graph_solid expects first/third curves parameterized in increasing X.
    outline[2]=(_curve2d(BSpline([0,0,1,1],np.array([[xa,yb],[xb,yb]]),1)),True)
    tool,checks=graph_solid(top,bottom,outline,planar_walls=True)
    return tool,{**evidence,'operation':'source-derived negative tool with explicit sharp end wall','protected_layer':{'max_source_z_mm':protected_top,'cutter_floor_z_mm':floor,'minimum_clearance_mm':floor-protected_top,'source_x_sections_checked':len(lower_max),'each_section_covers_full_transverse_layer':True},'sharp_walls':sharp,'roof_fit':record,'ambiguous_source_rays':ambiguous,'source_peak_depth_mm':float(depth.max()),'feature_preservation_complete':False,'limitation':'Local overhanging rays require full-source comparison; first material boundary used for cutting-tool roof.','kernel_checks':checks}




def audit_recess_material(mesh,shape,records,target):
    """Check source-evidenced material and void cores around detected recesses.

    Points too close to the original mesh for the requested resolution are
    excluded explicitly; this is a feature-core check, not a global fit bound.
    """
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN,TopAbs_OUT
    from OCP.gp import gp_Pnt
    from .validation import distances
    clearance=float(target*.5);classifier=BRepClass3d_SolidClassifier(shape);reports=[]
    for record in records:
        lo,hi=np.asarray(record['bounds_mm']);dx=max(hi[0]-lo[0],target);xs=np.linspace(lo[0]+dx*.03,hi[0]-dx*.03,9);ys=np.linspace(lo[1],hi[1],33);left,_=_heights(mesh,lo[0]-dx,ys);right,_=_heights(mesh,hi[0]+dx,ys);points=[];expected=[]
        for x in xs:
            section=mesh.section([1,0,0],[float(x),0,0]);ps=sorted(section.discrete,key=lambda p:p[:,2].mean())
            if len(ps)!=2:raise ValueError('Feature audit requires separated source layers')
            p=ps[-1];a=p[:-1];b=p[1:]
            for j,y in enumerate(ys):
                mask=((a[:,1]-y)*(b[:,1]-y)<=0)&(abs(b[:,1]-a[:,1])>1e-12);z=np.unique(np.round(a[mask,2]+(y-a[mask,1])/(b[mask,1]-a[mask,1])*(b[mask,2]-a[mask,2]),10))
                if len(z)<2 or len(z)%2:continue
                baseline=left[j]+(right[j]-left[j])*(x-(lo[0]-dx))/(hi[0]-lo[0]+2*dx)
                if z[0]-baseline>2*clearance:points.append([x,y,(z[0]+baseline)/2]);expected.append(False)
                for k in range(len(z)-1):
                    if z[k+1]-z[k]<=2*clearance:continue
                    points.append([x,y,(z[k]+z[k+1])/2]);expected.append(k%2==0)
        points=np.asarray(points);expected=np.asarray(expected,bool)
        if len(points):
            source_distance,_,_=distances(points,mesh.vertices,mesh.faces);keep=source_distance>=clearance;points=points[keep];expected=expected[keep];source_distance=source_distance[keep]
        else:source_distance=np.array([])
        mismatches=[]
        for point,inside,distance in zip(points,expected,source_distance):
            classifier.Perform(gp_Pnt(*map(float,point)),1e-7);state=classifier.State()
            if state!=(TopAbs_IN if inside else TopAbs_OUT):mismatches.append({'point_local_mm':point.tolist(),'expected_material':bool(inside),'actual_state':str(state),'source_clearance_mm':float(distance)})
        material=int(expected.sum());void=int((~expected).sum());passed=material>0 and void>0 and not mismatches
        reports.append({'source_bounds_mm':record['bounds_mm'],'material_core_points':material,'void_core_points':void,'excluded_source_boundary_band_mm':clearance,'mismatches':mismatches,'passed':passed,'definition':'source material/void classification at points at least half target tolerance from the original mesh; not a complete feature-surface deviation bound'})
    return {'detected_recesses':len(records),'passed':all(r['passed'] for r in reports),'regions':reports}



def assert_tool_excludes_protected_body(body,tool):
    """Fail closed if the actual CAD cutter intersects protected CAD material.

    Unlike source-section clearance, this checks the reconstructed body that is
    used in assembly. OCCT Common includes completely contained tools. Only
    closed-shell volume is integrated, so harmless face/edge contact is not
    mistaken for material volume. No model geometry or tolerances are changed.
    """
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.TopTools import TopTools_ListOfShape
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    if body.IsNull() or tool.IsNull() or not BRepCheck_Analyzer(body).IsValid() or not BRepCheck_Analyzer(tool).IsValid():
        raise ValueError('Protected CAD overlap check requires valid nonnull bodies')
    args=TopTools_ListOfShape();args.Append(body)
    tools=TopTools_ListOfShape();tools.Append(tool)
    op=BRepAlgoAPI_Common();op.SetArguments(args);op.SetTools(tools)
    op.SetNonDestructive(True);op.SetCheckInverted(True);op.SetRunParallel(False);op.Build()
    if not op.IsDone():raise ValueError('Protected CAD overlap computation did not complete')
    common=op.Shape()
    if common.IsNull() or not BRepCheck_Analyzer(common).IsValid():
        raise ValueError('Protected CAD overlap computation produced an unresolved result')
    explorer=TopExp_Explorer(common,TopAbs_SOLID);solids=0
    while explorer.More():solids+=1;explorer.Next()
    props=GProp_GProps()
    BRepGProp.VolumeProperties_s(common,props,1e-8,True,True)
    volume=abs(float(props.Mass()))
    if not np.isfinite(volume):raise ValueError('Protected CAD overlap volume is not finite')
    report={'method':'OCCT nondestructive serial Boolean Common against actual reconstructed lower body',
            'common_valid':True,'overlap_solids':solids,'overlap_closed_volume_mm3':volume,
            'volume_integration':'adaptive OCCT closed-shell properties, relative epsilon 1e-8',
            'passed':solids==0 and volume==0.,'source_sections_alone_used_for_protection':False,
            'geometry_changed':False}
    if not report['passed']:
        raise ValueError('Recess cutter intersects protected reconstructed lower material: '+str(report))
    return report
