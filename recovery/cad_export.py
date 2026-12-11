"""Separate physical CAD export validity from sampled fit acceptance."""
FIT_CHECKS=frozenset({'sampled_fidelity_within_target','reference_boundary_distance_within_target','baseline_source_fit_within_target'})
PHYSICAL=('valid_complete_solid','manifold_step_topology','manifold_source_topology','source_topology_preserved','source_immutable','exact_curve_on_surface_valid')

def classify(quality):
    q=quality or {};c=q.get('acceptance') or {};required=q.get('required_acceptance_checks')
    if required is not None and (not isinstance(required,list) or not required or not all(isinstance(k,str) and k for k in required)):
        return {'allowed':False,'above_tolerance':False,'reason':'Missing or malformed required-check declaration.'}
    if required is None:required=[k for k in c if k!='accepted']
    required=list(required)
    if q.get('criteria_policy')!='smooth_user_intent' and 'sampled_fidelity_within_target' not in required:required.append('sampled_fidelity_within_target')
    if q.get('criteria_policy')=='planar_source_fidelity' and 'planar_reconstruction_supported' not in required:required.append('planar_reconstruction_supported')
    physical=list(PHYSICAL)
    feature=q.get('declared_feature_edit')
    if feature and q.get('strategy')=='smooth_primitives' and isinstance(feature,dict) and (feature.get('bore_diameter_mm') is not None or feature.get('torus_major_radius_mm') is not None):
        physical.remove('source_topology_preserved');physical.append('design_topology_preserved')
    if not required or not all(c.get(k) is True for k in physical):
        return {'allowed':False,'above_tolerance':False,'reason':'CAD validity, topology, exact STEP or source-integrity checks did not pass.'}
    failed=[k for k in required if k!='accepted' and c.get(k) is not True]
    if c.get('accepted') is True:return {'allowed':not failed,'above_tolerance':False,'failed_checks':failed}
    if failed and set(failed)<=FIT_CHECKS:
        return {'allowed':True,'above_tolerance':True,'failed_checks':failed,'reason':'Valid CAD exceeds the requested fit target. Review the measured deviations before use.'}
    return {'allowed':False,'above_tolerance':False,'failed_checks':failed,'reason':'Required non-fit checks did not pass.'}
