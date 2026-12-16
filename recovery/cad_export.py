"""Separate physical CAD export validity from sampled fit acceptance."""
FIT_CHECKS=frozenset({'sampled_fidelity_within_target','original_upload_fit_within_target','reference_boundary_distance_within_target','baseline_source_fit_within_target'})
PHYSICAL=('valid_complete_solid','manifold_step_topology','manifold_source_topology','source_topology_preserved','source_immutable','exact_curve_on_surface_valid')

EXACT_CHECK = 'exact_curve_on_surface_valid'

def strict_exact_required(quality, policy=None):
    q = quality or {}
    reconstruction = q.get('reconstruction') or {}
    if q.get('strategy') == 'rounded_stock' or reconstruction.get('method') == 'countersunk_stock':
        return True
    mode = policy or q.get('validation_policy') or (q.get('representation') or {}).get('policy')
    if mode is not None:
        return mode == 'mesh'
    # Older reports have no mode. Keep strict source-fidelity reports strict.
    return q.get('criteria_policy', 'source_fidelity') in ('source_fidelity', 'planar_source_fidelity')

def apply_validation_policy(quality, policy):
    """Set validation requirements without changing geometry or measured results."""
    q = quality
    q['validation_policy'] = policy
    checks = q.get('acceptance') or {}
    required = q.get('required_acceptance_checks')
    if required is None:
        required = [k for k in checks if k != 'accepted']
    if isinstance(required, list):
        required = [k for k in required if k != EXACT_CHECK]
        if policy == 'mesh':
            required.append(EXACT_CHECK)
        q['required_acceptance_checks'] = list(dict.fromkeys(required))
        checks['accepted'] = bool(required) and all(checks.get(k) is True for k in required)
    return q

CHECK_EXPLANATIONS = {
    'valid_complete_solid': 'The CAD is not a valid closed solid. Repair openings or invalid geometry in a copy of the mesh, then convert again.',
    'manifold_step_topology': 'CAD faces do not form a manifold boundary. The solid may contain gaps or invalid edge connections; try another recovery mode or repair the mesh.',
    'manifold_source_topology': 'The working mesh is not manifold. Repair open boundaries or nonmanifold connections before converting.',
    'source_topology_preserved': 'The conversion changed the source topology, such as openings or connected parts. Review the mesh and try a mode that preserves those features.',
    'design_topology_preserved': 'The requested design topology was not preserved. Review the feature dimensions and try again.',
    'source_immutable': 'The source-integrity check failed. Reopen the original mesh and start a new conversion.',
    EXACT_CHECK: 'Strict Mesh Fidelity could not verify exact curve-on-surface consistency. STEP export is blocked in this mode; try Smooth analytic or Faceted STEP, or repair the source.',
    'cad_surface_contact_screen_passed': 'The CAD surface-intersection check did not pass. Intersecting surfaces can make solid edits unreliable; repair the mesh or try another recovery mode.',
    'has_recovered_curved_faces': 'No supported curved CAD faces were recovered. Try Faceted STEP to preserve the source facets.',
}

def failed_check_reason(failed):
    return ' '.join(CHECK_EXPLANATIONS.get(k, f"The {k.replace('_', ' ')} check did not pass. Review the evaluation report, repair the relevant geometry or dimensions, and try again.") for k in failed)

def classify(quality, policy=None):
    q=quality or {};c=q.get('acceptance') or {};required=q.get('required_acceptance_checks')
    reconstruction = q.get('reconstruction') or {}
    if reconstruction.get('method') == 'radial_section_vessel':
        screen = q.get('cad_surface_contact_screen') or {}
        if not (c.get('cad_surface_contact_screen_passed') is True and screen.get('passed') is True
                and screen.get('complete') is True and screen.get('status') == 'no_contacts_detected'
                and screen.get('confirmed_contacts') == []):
            return {'allowed':False,'above_tolerance':False,
                    'reason':'The reconstructed cavity has not passed a complete surface-intersection check. Intersecting walls can make solid edits unreliable; run Auto again to check the cavity before exporting STEP.'}
    if required is not None and (not isinstance(required,list) or not required or not all(isinstance(k,str) and k for k in required)):
        return {'allowed':False,'above_tolerance':False,'reason':'The validation report is incomplete or malformed, so STEP export cannot be verified. Run a new conversion; download the log if this happens again.'}
    if required is None:required=[k for k in c if k!='accepted']
    required=list(required)
    if q.get('criteria_policy')!='smooth_user_intent' and 'sampled_fidelity_within_target' not in required:required.append('sampled_fidelity_within_target')
    if q.get('criteria_policy')=='planar_source_fidelity' and 'planar_reconstruction_supported' not in required:required.append('planar_reconstruction_supported')
    physical=[k for k in PHYSICAL if k != EXACT_CHECK]
    if strict_exact_required(q, policy):physical.append(EXACT_CHECK)
    else:required=[k for k in required if k != EXACT_CHECK]
    if (q.get('representation') or {}).get('classification')=='general_smooth_fair_regions':
        fair_required=['recovered_regions_preserved','source_features_preserved','positive_section_thickness','nonintersecting_sampled_sections','shared_smooth_boundaries']
        for check in fair_required:
            if check not in required:required.append(check)
        physical.extend(fair_required)
    feature=q.get('declared_feature_edit')
    if feature and q.get('strategy')=='smooth_primitives' and isinstance(feature,dict) and (feature.get('bore_diameter_mm') is not None or feature.get('torus_major_radius_mm') is not None):
        physical.remove('source_topology_preserved');physical.append('design_topology_preserved')
    if not any(k in c for k in PHYSICAL):
        message=(q.get('reconstruction') or {}).get('message') or 'This recovery method could not build a supported CAD candidate.'
        return {'allowed':False,'above_tolerance':False,'reason':message+' No CAD export was approved. Try another recovery mode or repair a copy of the source mesh.'}

    if not required or not all(c.get(k) is True for k in physical):
        failed=[k for k in physical if c.get(k) is not True]
        return {'allowed':False,'above_tolerance':False,'failed_checks':failed,'reason':failed_check_reason(failed) or 'The required geometry checks are missing. Reconvert the mesh to produce a complete validation report.'}
    failed=[k for k in required if k!='accepted' and c.get(k) is not True]
    if not failed:return {'allowed':True,'above_tolerance':False,'failed_checks':[]}
    if failed and set(failed)<=FIT_CHECKS:
        return {'allowed':True,'above_tolerance':True,'failed_checks':failed,'reason':'Valid CAD exceeds the requested fit target. Review the measured deviations before use.'}
    return {'allowed':False,'above_tolerance':False,'failed_checks':failed,'reason':failed_check_reason(failed)}

