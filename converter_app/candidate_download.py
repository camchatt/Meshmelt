"""Candidate availability is separate from reconstruction quality acceptance.

Keep recovery.cad_export.classify strict: fitters use it to select geometry.
A finished candidate can be downloaded without claiming those checks passed.
"""
from recovery.cad_export import FIT_CHECKS, PHYSICAL, classify, strict_exact_required

CHECK_LABELS = {
    'valid_complete_solid': 'Closed solid validity',
    'sampled_fidelity_within_target': 'Sampled mesh-to-CAD fit',
    'original_upload_fit_within_target': 'Fit to the original upload',
    'source_topology_preserved': 'Source topology preserved',
    'design_topology_preserved': 'Design topology preserved',
    'manifold_step_topology': 'Manifold CAD topology',
    'exact_curve_on_surface_valid': 'CAD edge-to-surface consistency',
    'manifold_source_topology': 'Manifold source topology',
    'source_immutable': 'Source integrity',
    'source_intersection_preflight_passed': 'Source surface-intersection check',
    'has_recovered_curved_faces': 'Recovered curved CAD surfaces',
    'cad_surface_contact_screen_passed': 'CAD surface-intersection screen',
    'quality_report': 'Quality report available',
    'required_acceptance_checks': 'Required check declaration',
    'conversion_acceptance': 'Overall conversion acceptance',
}


def candidate_download(job):
    """Describe warnings without promoting a rejected candidate to accepted.

    File existence is checked by MeshJobs and the download route. Failed or
    unfinished workers can leave partial files and are never made available.
    """
    quality = job.get('quality') or {}
    checks = quality.get('acceptance') or {}
    declared = quality.get('required_acceptance_checks')
    policy = job.get('policy')
    exact_required = strict_exact_required(quality, policy)
    results = []

    def add(key, status):
        if not any(row['check'] == key for row in results):
            results.append({'check': key, 'label': CHECK_LABELS.get(key, key.replace('_', ' ').capitalize()), 'status': status})

    if not quality or not checks:
        add('quality_report', 'not_verified')
    else:
        if declared is None:
            required = [key for key in checks if key != 'accepted']
        elif not isinstance(declared, list) or not declared or not all(isinstance(key, str) and key for key in declared):
            required = []
            add('required_acceptance_checks', 'not_verified')
        else:
            required = list(declared)
        physical = [key for key in PHYSICAL if key != 'exact_curve_on_surface_valid' or exact_required]
        required = [key for key in required if key != 'exact_curve_on_surface_valid' or exact_required]
        feature = quality.get('declared_feature_edit')
        if quality.get('strategy') == 'smooth_primitives' and isinstance(feature, dict) and (feature.get('bore_diameter_mm') is not None or feature.get('torus_major_radius_mm') is not None):
            physical.remove('source_topology_preserved')
            physical.append('design_topology_preserved')
        if quality.get('criteria_policy') != 'smooth_user_intent':
            required.append('sampled_fidelity_within_target')
        for key in dict.fromkeys(required + physical):
            if key != 'accepted' and checks.get(key) is not True:
                add(key, 'failed' if checks.get(key) is False else 'not_verified')
        # Older rejected reports retain their original acceptance truth. Explain
        # the exact diagnostic instead of promoting or rewriting that report.
        if not results and checks.get('accepted') is not True and checks.get('exact_curve_on_surface_valid') is False:
            add('exact_curve_on_surface_valid','failed')
        if not results and (checks.get('accepted') is not True or not classify(quality, policy)['allowed']):
            add('conversion_acceptance', 'not_verified')
    if job.get('source_intersections', {}).get('passed') is False:
        add('source_intersection_preflight_passed', 'failed')
    allowed = (job.get('status') in ('complete', 'rejected')
               or (job.get('status') == 'running' and job.get('export_complete') is True
                   and classify(quality, policy)['allowed']))
    warning = bool(results)
    reason = None
    if warning:
        details = '; '.join(f"{row['label']} ({row['check']}): {'failed' if row['status'] == 'failed' else 'not verified'}" for row in results)
        reason = 'Checks not passed: ' + details + '. The generated STEP is available as a candidate; CAD import or edits may fail. Inspect it before use.'
    return {
        'allowed': allowed,
        'warning_required': warning,
        'above_tolerance': any(row['check'] in FIT_CHECKS for row in results),
        'failed_checks': [row['check'] for row in results],
        'check_results': results,
        'reason': reason,
    }


def step_download_filename(job):
    """Use the original display name while keeping internal artifact paths fixed."""
    import re
    from pathlib import Path
    name = str(job.get('name') or 'model').replace('\\', '/').rsplit('/', 1)[-1]
    stem = Path(name).stem
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', '_', stem).strip(' .') or 'model'
    return stem + '_meshmelt.step'
