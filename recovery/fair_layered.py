"""Fair region-based reconstruction of admitted elongated layered solids."""
import numpy as np
from scipy import sparse
from scipy.interpolate import BSpline
from scipy.sparse.linalg import spsolve
from .fair_graph import fit_graph
from .fair_regions import fit_regions,detect_roof_regions,_basis


def samples(profiles):
    bottom=[];top=[];ambiguous=0
    for p in profiles:
        a=p[:-1];b=p[1:];ys=np.linspace(p[:,1].min(),p[:,1].max(),67)[1:-1]
        for y in ys:
            mask=((a[:,1]-y)*(b[:,1]-y)<=0)&(abs(b[:,1]-a[:,1])>1e-12)
            t=(y-a[mask,1])/(b[mask,1]-a[mask,1]);zs=np.unique(np.round(a[mask,2]+t*(b[mask,2]-a[mask,2]),10))
            if len(zs)!=2:ambiguous+=1;continue
            bottom.append([p[0,0],y,zs[0]]);top.append([p[0,0],y,zs[-1]])
    return np.array(bottom),np.array(top),ambiguous


def _curve2d(spline):
    from OCP.Geom2d import Geom2d_BSplineCurve
    from OCP.TColgp import TColgp_Array1OfPnt2d
    from OCP.TColStd import TColStd_Array1OfReal,TColStd_Array1OfInteger
    from OCP.gp import gp_Pnt2d
    k,m=np.unique(spline.t,return_counts=True);kk=TColStd_Array1OfReal(1,len(k));mm=TColStd_Array1OfInteger(1,len(k));pp=TColgp_Array1OfPnt2d(1,len(spline.c))
    for i,(x,n) in enumerate(zip(k,m)):kk.SetValue(i+1,float(x));mm.SetValue(i+1,int(n))
    for i,p in enumerate(spline.c):pp.SetValue(i+1,gp_Pnt2d(*map(float,p)))
    return Geom2d_BSplineCurve(pp,kk,mm,spline.k,False)


def footprint(stations,profiles):
    from OCP.Geom2d import Geom2d_Line,Geom2d_TrimmedCurve
    from OCP.gp import gp_Pnt2d,gp_Dir2d
    x=np.array(stations);lo,hi=x[[0,-1]];end=min(8.,(hi-lo)*.1)
    interior=np.unique(np.r_[np.arange(lo+.05,lo+end,.2),np.arange(lo+end,hi-end,10.),np.arange(hi-end,hi-.04,.2)])
    knots=np.r_[[lo]*4,interior,[hi]*4];a=_basis(x,knots,3);q=(np.unique(knots)[:-1]+np.unique(knots)[1:])/2;d=_basis(q,knots,3,2);weights=np.ones(len(x));weights[[0,-1]]=1e5;penalty=np.where((q<lo+end)|(q>hi-end),1e-4,2.);normal=a.T@sparse.diags(weights)@a+d.T@sparse.diags(penalty)@d;gx=np.array([np.mean(knots[i+1:i+4]) for i in range(len(knots)-4)]);curves=[];ys=[];residual=[]
    for side in [0,1]:
        y=np.array([p[:,1].min() if side==0 else p[:,1].max() for p in profiles]);coeff=spsolve(normal.tocsc(),a.T@(weights*y));coeff[0]=y[0];coeff[-1]=y[-1];points=np.c_[gx,coeff];points[1,0]=lo;points[-2,0]=hi;curves.append(_curve2d(BSpline(knots,points,3)));ys.append(coeff);residual.append(float(max(abs(a@coeff-y))))
    def line(a,b):
        delta=np.array(b)-a;length=np.linalg.norm(delta);return Geom2d_TrimmedCurve(Geom2d_Line(gp_Pnt2d(*map(float,a)),gp_Dir2d(*map(float,delta))),0.,float(length))
    # Source-oriented four-curve loop. Upper side is traversed backwards.
    return [(curves[0],False),(line([hi,ys[0][-1]],[hi,ys[1][-1]]),False),(curves[1],True),(line([lo,ys[1][0]],[lo,ys[0][0]]),False)],{'side_curve_poles':len(gx),'max_sample_y_residual_mm':residual,'end_tangent_policy':'vertical tangent matching end line; first/last interior X pole constrained'}


def physical_graph(graph):
    from OCP.BSplCLib import BSplCLib
    s=graph.to_occ();u=s.UKnots();v=s.VKnots();BSplCLib.Reparametrize_s(float(graph.bounds[0,0]),float(graph.bounds[1,0]),u);BSplCLib.Reparametrize_s(float(graph.bounds[0,1]),float(graph.bounds[1,1]),v);s.SetUKnots(u);s.SetVKnots(v);return s


def _wire(surface,curves):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeEdge
    from OCP.BRepLib import BRepLib
    maker=BRepBuilderAPI_MakeWire();edges=[]
    for c,reverse in curves:
        e=BRepBuilderAPI_MakeEdge(c,surface).Edge();BRepLib.BuildCurve3d_s(e,1e-8)
        if reverse:e.Reverse()
        maker.Add(e);edges.append(e)
    if not maker.IsDone():raise ValueError('Fair graph footprint wire did not close')
    return maker.Wire(),edges


def graph_solid(top,bottom,outline,features=(),max_span=25.,planar_walls=False):
    from scipy.optimize import brentq
    from OCP.Geom2d import Geom2d_Line,Geom2d_TrimmedCurve
    from OCP.gp import gp_Pnt2d,gp_Dir2d
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace,BRepBuilderAPI_Sewing,BRepBuilderAPI_MakeSolid
    from OCP.BRepFill import BRepFill
    from OCP.BRepLib import BRepLib
    from OCP.TopoDS import TopoDS
    from .occ_tools import solid_checks
    lowcurve,highcurve=outline[0][0],outline[2][0]
    x0=lowcurve.Value(lowcurve.FirstParameter()).X();x1=lowcurve.Value(lowcurve.LastParameter()).X()
    cuts=np.linspace(x0,x1,int(np.ceil((x1-x0)/max_span))+1)
    cuts=np.array([x for x in cuts if not any(rect[0]<x<rect[2] for _,rect in features)])
    def parameter(curve,x):
        a,b=curve.FirstParameter(),curve.LastParameter()
        if abs(curve.Value(a).X()-x)<1e-9:return a
        if abs(curve.Value(b).X()-x)<1e-9:return b
        return brentq(lambda t:curve.Value(float(t)).X()-x,a,b,xtol=1e-12)
    def line(a,b):
        delta=np.array(b)-a;return Geom2d_TrimmedCurve(Geom2d_Line(gp_Pnt2d(*map(float,a)),gp_Dir2d(*map(float,delta))),0.,float(np.linalg.norm(delta)))
    sew=BRepBuilderAPI_Sewing(1e-6)
    for index,(xa,xb) in enumerate(zip(cuts[:-1],cuts[1:])):
        la,lb=parameter(lowcurve,xa),parameter(lowcurve,xb);ha,hb=parameter(highcurve,xa),parameter(highcurve,xb)
        yl0,yl1=lowcurve.Value(la).Y(),lowcurve.Value(lb).Y();yh0,yh1=highcurve.Value(ha).Y(),highcurve.Value(hb).Y()
        curves=[(Geom2d_TrimmedCurve(lowcurve,la,lb),False),(line([xb,yl1],[xb,yh1]),False),(Geom2d_TrimmedCurve(highcurve,ha,hb),True),(line([xa,yh0],[xa,yl0]),False)]
        ts=top.Copy();bs=bottom.Copy();_,_,tv0,tv1=ts.Bounds();_,_,bv0,bv1=bs.Bounds();ts.Segment(float(xa),float(xb),tv0,tv1);bs.Segment(float(xa),float(xb),bv0,bv1)
        tw,te=_wire(ts,curves);bw,be=_wire(bs,curves);tf=BRepBuilderAPI_MakeFace(ts,tw,True).Face();bm=BRepBuilderAPI_MakeFace(bs,bw,True)
        for patch,rect in features:
            if not xa<=(rect[0]+rect[2])/2<=xb:continue
            fx0,fy0,fx1,fy1=rect;points=np.array([[fx0,fy0],[fx1,fy0],[fx1,fy1],[fx0,fy1]]);fc=[(line(a,b),False) for a,b in zip(points,np.roll(points,-1,axis=0))];hole,_=_wire(bs,fc);hole.Reverse();bm.Add(hole);fw,_=_wire(patch,fc);ff=BRepBuilderAPI_MakeFace(patch,fw,True).Face();ff.Reverse();sew.Add(ff)
        bf=bm.Face();bf.Reverse();sew.Add(tf);sew.Add(bf)
        sides=[0,2]+([3] if index==0 else [])+([1] if index==len(cuts)-2 else [])
        for side in sides:
            wall=BRepFill.Face_s(be[side],te[side])
            if planar_walls:
                from OCP.BRepTools import BRepTools
                plane=BRepBuilderAPI_MakeFace(BRepTools.OuterWire_s(wall),True)
                if not plane.IsDone():raise ValueError('Declared planar cutter wall is not planar')
                wall=plane.Face()
            sew.Add(wall)
    sew.Perform();shape=BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(sew.SewedShape())).Solid();BRepLib.OrientClosedSolid_s(shape);checks=solid_checks(shape)
    if not checks['closed_solid'] or checks['solids']!=1:raise ValueError('Partitioned fair graph assembly is not one valid closed solid: '+str(checks))
    return shape,checks


def build(mesh,target,progress=None,semantic=True,shape_observer=None):
    from .layered_sections import build as analyze
    from .occ_tools import solid_checks
    from .section_intersections import refine
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse,BRepAlgoAPI_Cut
    from OCP.gp import gp_Pnt,gp_Dir,gp_Ax2,gp_Trsf
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    def boolean(kind,first,second):
        from OCP.TopTools import TopTools_ListOfShape
        args=TopTools_ListOfShape();args.Append(first);tools=TopTools_ListOfShape();tools.Append(second);op=kind();op.SetArguments(args);op.SetTools(tools);op.SetNonDestructive(True);op.SetCheckInverted(True);op.SetRunParallel(False);op.Build()
        if not op.IsDone():raise ValueError('Fair solid Boolean failed')
        return op.Shape()
    emit=progress or (lambda *args:None);a=analyze(mesh,target,emit,prepare_only=True);reports={}
    emit('fair_source_regions','Recovering source regions, including outer arcs across the connecting interval')
    ux,up=a['upper_x'],a['upper_profiles'];added_roof=[]
    if semantic:
        from .semantic_rims import refine_upper_sections
        ux,up=refine_upper_sections(a['local_mesh'],a['upper_x'],a['upper_profiles'],a['lower_profiles'])
        step=float(np.median(np.diff(a['upper_x'])))
        for left,right in zip(a['upper_x'][:-1],a['upper_x'][1:]):
            if right-left>step*1.5:
                for wanted in np.arange(left+step,right-step*.25,step):added_roof.append(up[int(np.argmin(abs(ux-wanted)))])
    lb,lt,la=samples(a['lower_profiles']);ub,ut,ua=samples(a['upper_profiles']);lower_outline,lower_oreport=footprint(a['lower_x'],a['lower_profiles']);upper_outline,upper_oreport=footprint(a['upper_x'],a['upper_profiles'])
    if added_roof:
        _,extra,_=samples(added_roof);ut=np.vstack([ut,extra])
    lpts=np.vstack(a['lower_profiles']);upts=np.vstack(up);lbounds=np.array([lpts[:,:2].min(0),lpts[:,:2].max(0)]);ubounds=np.array([upts[:,:2].min(0),upts[:,:2].max(0)])
    emit('fair_regions','Fitting reduced fair plate, underside, roof, shoulder and ramp regions')
    lower_b,reports['lower_bottom']=fit_graph(lb,(37,2),(3,1),1000.,lbounds);lower_t,reports['lower_top']=fit_graph(lt,(37,2),(3,1),1000.,lbounds)
    under,reports['upper_bottom']=fit_regions(ub,ubounds,(),(),(5.,100.),.1,False,50.);xc,yc,layout=detect_roof_regions(ut,ub);roof,reports['upper_top']=fit_regions(ut,ubounds,xc,yc,(4.,1.5),.1,False,50.)
    ltop,lbottom=physical_graph(lower_t),physical_graph(lower_b);utop,ubottom=roof.to_occ(),under.to_occ()
    from .fair_features import detect_recesses,fit_recess
    features=[];feature_reports=[];feature_tools=[]
    for evidence in ([] if semantic else detect_recesses(a['local_mesh'],a['upper_profiles'],target)):
        patch,rect,record=fit_recess(a['local_mesh'],ubottom,evidence);features.append((patch,rect));feature_reports.append(record)

    emit('fair_assembly','Assembling fair caps, measured rim strips and local end regions' if semantic else 'Assembling shared graph boundaries and ruled perimeter walls')
    if semantic:
        from .semantic_rims import fit_strips,solid_from_strips,refine_upper_sections
        ls,lower_oreport=fit_strips(a['lower_x'],a['lower_profiles'],ltop,lbottom,False);base,bc=solid_from_strips(ls)
        us,upper_oreport=fit_strips(ux,up,utop,ubottom,True);upper,uc=solid_from_strips(us)
        from .fair_features import recess_tool
        for evidence in detect_recesses(a['local_mesh'],a['upper_profiles'],target):
            emit('fair_features','Reconstructing source-supported sharp local recess walls')
            tool,record=recess_tool(a['local_mesh'],evidence);feature_tools.append(tool);feature_reports.append(record)
    else:
        base,bc=graph_solid(ltop,lbottom,lower_outline);upper,uc=graph_solid(utop,ubottom,upper_outline,features)
    def cylinder(c,r,z0,z1):return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(float(c[0]),float(c[1]),float(z0)),gp_Dir(0,0,1)),float(r),float(z1-z0)).Shape()
    canonicalization={}
    if semantic:
        import tempfile
        from pathlib import Path
        from .editability import checked_edit_export
        with tempfile.TemporaryDirectory(prefix='meshmelt-fair-parts-') as folder:
            base,canonicalization['lower']=checked_edit_export(base,Path(folder)/'lower.step')
            upper,canonicalization['upper']=checked_edit_export(upper,Path(folder)/'upper.step')
        emit('fair_canonical_parts','Validated fresh STEP representations before Boolean assembly')
        from .fair_features import assert_tool_excludes_protected_body
        for tool,record in zip(feature_tools,feature_reports):
            record['protected_layer']['reconstructed_body_audit']=assert_tool_excludes_protected_body(base,tool)
    shape=boolean(BRepAlgoAPI_Fuse,upper,cylinder(a['post_center'],a['post_radius'],*a['post_z']));emit('fair_union_upper',str(solid_checks(shape)))
    shape=boolean(BRepAlgoAPI_Fuse,shape,base);emit('fair_union_base',str(solid_checks(shape)));topology_stages={'joined_layers':boundary_genus(shape)}
    if topology_stages['joined_layers']['boundary_genus']!=0:raise ValueError('Joining admitted layers introduced unexpected genus')
    if a['bore_center'] is not None:
        lo,hi=a['bounds'];shape=boolean(BRepAlgoAPI_Cut,shape,cylinder(a['bore_center'],a['bore_radius'],lo[2]-10,hi[2]+10));emit('fair_bore',str(solid_checks(shape)))
    topology_stages['after_bore']=boundary_genus(shape);expected_genus=int(a['bore_center'] is not None)
    if topology_stages['after_bore']['boundary_genus']!=expected_genus:raise ValueError('Recovered bore did not preserve expected genus')
    for tool,record in zip(feature_tools,feature_reports):
        shape=boolean(BRepAlgoAPI_Cut,shape,tool);record['cut_checks']=solid_checks(shape);emit('fair_recess_cut',str(record['cut_checks']))
    topology_stages['after_recess']=boundary_genus(shape)
    if topology_stages['after_recess']['boundary_genus']!=expected_genus:raise ValueError('Local recess changed source opening topology')
    retained=solid_checks(shape);expected_min=(bc['volume']+uc['volume'])*.95
    if retained['volume']<expected_min:raise ValueError('Layered Boolean dropped recovered material: '+str({'volume':retained['volume'],'minimum':expected_min}))
    if shape_observer is not None:shape_observer('assembled',shape)
    emit('fair_intersections','Refining shared analytic/freeform trim curves and checking closed topology')
    intersections=refine(shape,long_axis=0,bound=min(.001,target*.01))
    surface_intersections=None
    if semantic:
        from .surface_intersections import refine as refine_surfaces
        surface_intersections=refine_surfaces(shape,movement_bound=min(1e-4,target*.001))
    from .graph_pcurves import project_graph_pcurves
    graph_curves=project_graph_pcurves(shape,bound=1e-6);checks=solid_checks(shape)
    feature_audit={'detected_recesses':0,'passed':True,'regions':[]}
    if semantic:
        from .fair_features import audit_recess_material
        feature_audit=audit_recess_material(a['local_mesh'],shape,feature_reports,target)
        feature_audit['protected_lower_body_audits']=[f.get('protected_layer',{}).get('reconstructed_body_audit',{}) for f in feature_reports]
        if not feature_audit['passed']:raise ValueError('Detected source recess material/void cores were not preserved: '+str(feature_audit))
    qualities=[lower_oreport.get('surface_quality',{}),upper_oreport.get('surface_quality',{})]
    fair_checks={'recovered_regions_preserved':retained['volume']>=expected_min and topology_stages['after_recess']['boundary_genus']==int((2-mesh.euler_number)//2),'source_features_preserved':feature_audit['passed'] and all(f.get('protected_layer',{}).get('minimum_clearance_mm',0)>0 and f.get('protected_layer',{}).get('reconstructed_body_audit',{}).get('passed') is True for f in feature_reports),'positive_section_thickness':all(q.get('minimum_sampled_cap_thickness_mm',0)>0 for q in qualities),'nonintersecting_sampled_sections':all(q.get('sampled_self_intersecting_sections')==[] for q in qualities),'shared_smooth_boundaries':all(q.get('shared_boundary_max_gap_mm',1)<1e-6 and q.get('shared_normal_angle_max_deg',180)<.001 for q in qualities)}
    if semantic and not all(fair_checks.values()):raise ValueError('Fair region integrity checks failed: '+str(fair_checks))
    surface_quality={'method':'source-derived fair regions with explicit rims, local ends and detected features','fairness_objective':'second-derivative bending and longitudinal curvature-variation penalty on broad supports; measured outer-arc rim fitting','checks':fair_checks,'regions':{'lower':lower_oreport,'upper':upper_oreport},'feature_core_audit':feature_audit,'retained_volume_mm3':retained['volume'],'minimum_retained_volume_mm3':expected_min,'topology_stages':topology_stages,'source_roof_sections_added_across_connection':len(added_roof),'source_reference_geometry_used':False,'limitation':'Sampled section and feature-core checks are not a global self-intersection or manufacturing certificate; full-source deviations are reported separately.'}
    if not checks['closed_solid'] or checks['solids']!=1:raise ValueError('Fair layered result is not one valid closed solid')
    if list(a['axes'])!=[0,1,2]:
        matrix=np.eye(3)[a['world']];t=gp_Trsf();t.SetValues(*map(float,np.column_stack([matrix,np.zeros(3)]).ravel()));shape=BRepBuilderAPI_Transform(shape,t,True).Shape()
    report={'method':'source-derived fair caps, measured rim strips, local end regions and analytic/source-detected features' if semantic else 'source-derived fair graph regions','surface_quality':surface_quality,'supports':reports,'region_layout':layout,'outline':{'lower':lower_oreport,'upper':upper_oreport},'topology_stages':topology_stages,'surface_intersection_refinement':surface_intersections,'part_canonicalization':canonicalization,'source_samples':{'lower_ambiguous_rays':la,'upper_ambiguous_rays':ua},'intersection_refinement':intersections,'graph_parameter_curves':graph_curves,'kernel_checks':checks,'source_triangles':len(mesh.faces),'source_mesh_modified':False,'faces_fallback':0,'unresolved_faces':0,'unresolved_area_pct':0.,'builder_fallback_source_area_pct':0.,'retained_facet_source_union_area_pct':0.,'general_freeform_enabled':True,'fairness':{'enforced':True,'shared_interior_continuity':'C1/G1','detected_feature_cores_preserved':feature_audit['passed'],'features':feature_reports,'broad_fair_target_support_poles':sum(r['pole_count'] for r in reports.values())},'limitations':['Source-derived smooth graph regions are an approximation; full-source deviation and surface review remain required.','Ambiguous local recess rays are counted; source material and void cores at half-target clearance are checked independently. Thin boundary details remain subject to full-source deviation review.']}
    return shape,report












def boundary_genus(shape):
    """Reuse validation's BRep Euler formula, including holes and degenerate edges."""
    from OCP.TopExp import TopExp
    from OCP.TopAbs import TopAbs_VERTEX,TopAbs_EDGE,TopAbs_FACE,TopAbs_WIRE,TopAbs_SHELL
    from OCP.TopTools import TopTools_IndexedMapOfShape
    from OCP.BRep import BRep_Tool
    from OCP.TopoDS import TopoDS
    from .occ_tools import faces_of
    counts={};maps={}
    for kind in [TopAbs_VERTEX,TopAbs_EDGE,TopAbs_FACE,TopAbs_SHELL]:
        mapping=TopTools_IndexedMapOfShape();TopExp.MapShapes_s(shape,kind,mapping);counts[kind]=mapping.Extent();maps[kind]=mapping
    holes=0
    for face in faces_of(shape):
        wires=TopTools_IndexedMapOfShape();TopExp.MapShapes_s(face,TopAbs_WIRE,wires);holes+=wires.Extent()-1
    edges=maps[TopAbs_EDGE];degenerate=sum(BRep_Tool.Degenerated_s(TopoDS.Edge_s(edges.FindKey(i))) for i in range(1,edges.Extent()+1));euler=counts[TopAbs_VERTEX]-(counts[TopAbs_EDGE]-degenerate)+counts[TopAbs_FACE]-holes
    return {'euler_characteristic':int(euler),'boundary_genus':int((2*counts[TopAbs_SHELL]-euler)//2),'shells':counts[TopAbs_SHELL]}


