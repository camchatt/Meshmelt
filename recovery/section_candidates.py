"""Source-derived section fitters and the common Smooth acceptance gate."""
from pathlib import Path
import json

import numpy as np

from .cad_export import classify
from .editability import checked_edit_export
from .topology_audit import step_audit, stl_audit
from .validation import digest, validate


def validate_candidate(source, output, shape, construction, target, samples, *, require_exact=False):
    source_hash = digest(source)
    serialized, serialization = checked_edit_export(shape, output, require_exact=require_exact)
    if construction["strategy"] == "radial_section_vessel":
        from .cad_contacts import check_surface_contacts
        screen = check_surface_contacts(serialized, Path(output).with_suffix(".contacts.json"),
                                        max_triangles=500000, time_limit=90.)
        construction["surface_contact_screen"] = screen
        if not screen["passed"]:
            raise ValueError("CAD surface contact check: " + screen["status"] + ". " + screen.get("reason", ""))
    construction.update(serialization=serialization, faces_fallback=0, unresolved_faces=0,
                        unresolved_area_pct=0., retained_facet_source_area_pct=0.)
    construction.setdefault("bspline_source_area_pct", 100.)
    # Large periodic supports need a practical tessellation. All mesh vertices
    # and centroids are still compared, and reverse points use the exact CAD.
    proxy = {"proxy_deflection": min(.05, target / 4), "proxy_angle": .2} if construction["strategy"] == "radial_section_vessel" else {}
    report = validate(source, output, target, samples, upstream=construction,
                      reverse_budget=max(samples + 1000, 10000), **proxy)
    step = step_audit(output, shape=serialized)
    mesh = stl_audit(source)["exact_coordinate_weld"]
    acceptance = report["acceptance"]
    acceptance.update(
        source_immutable=digest(source) == source_hash,
        exact_curve_on_surface_valid=step["exact_curve_on_surface_valid"],
        manifold_step_topology=step["free_boundary_edges"] == 0
        and step["nonmanifold_or_invalid_edge_uses"] == 0,
        manifold_source_topology=all(mesh[k] == 0 for k in (
            "boundary_edges", "nonmanifold_edges", "nonmanifold_vertex_links")),
    )
    if "surface_contact_screen" in construction:
        acceptance["cad_surface_contact_screen_passed"] = construction["surface_contact_screen"]["passed"]
        report["cad_surface_contact_screen"] = construction["surface_contact_screen"]
    required = [key for key in acceptance if key != "accepted"
                and (require_exact or key != "exact_curve_on_surface_valid")]
    acceptance["accepted"] = all(acceptance[key] for key in required)
    report.update(required_acceptance_checks=required, topology_audit={"step": step})
    return report, serialized


def _sectionable(mesh):
    return (512 <= len(mesh.faces) <= 100_000 and mesh.is_watertight
            and mesh.is_winding_consistent and mesh.body_count == 1 and mesh.volume > 0)


def try_section_fit(mesh, source, output, options, emit, runtime, samples, *, original_profiles=None):
    """Build and validate a geometry-selected candidate against its measured input."""
    from .section_fitting import axial_loft, principal_axes, radial_vessel

    if not _sectionable(mesh):
        return None
    target = options.max_deviation_mm
    fitters = []
    if original_profiles is not None:
        from mesh2cad.segment import load_mesh

        original = load_mesh(str(original_profiles))
        if _sectionable(original) and original.euler_number == mesh.euler_number == 2:
            axes = principal_axes(original)
            spans = np.ptp(original.vertices @ axes, axis=0)
            if spans[2] > 1.15 * max(spans[:2]):
                fitters.extend([
                    ("Original vessel profiles with a repaired cavity", original_profiles,
                     lambda: radial_vessel(original, target, ordered_cavity=True), .01 * original.scale),
                    ("Radial vessel sections from the original mesh", original_profiles,
                     lambda: radial_vessel(original, target), .01 * original.scale),
                ])
    if mesh.euler_number == 0:
        from .closed_tube import build as build_closed_tube
        fitters.append(("Closed tube", source, lambda: build_closed_tube(mesh), None))
    elif mesh.euler_number == 2:
        axes = principal_axes(mesh)
        spans = np.ptp(mesh.vertices @ axes, axis=0)
        if spans[2] > 1.15 * max(spans[:2]):
            fitters.extend([
                ("Radial vessel sections", source, lambda: radial_vessel(mesh, target), None),
                ("Axial section loft", source, lambda: axial_loft(mesh, axes, target), None),
            ])

    output = Path(output)
    candidate = output.with_name("section-fit-" + output.name)
    for label, reference, build_candidate, fit_limit in fitters:
        try:
            emit("section_fit", f"Checking {label.lower()} against the source geometry")
            shape, construction = build_candidate()
            emit("validate", f"Checking {label.lower()} STEP trims and bidirectional deviation")
            report, serialized = validate_candidate(reference, candidate, shape, construction, target, samples)
        except (ValueError, RuntimeError, np.linalg.LinAlgError) as error:
            emit("section_fit_declined", f"{label}: {error}")
            continue
        export = classify(report)
        forward = report["fidelity"]["mesh_to_step_max_with_proxy_bound_mm"]
        reverse = report["fidelity"]["step_to_mesh_max_with_proxy_bound_mm"]
        # Auto can keep a closed, fully audited axial loft when only fit missed
        # its target. This candidate is already a complete, compact solid.
        axial_warning = construction["strategy"] == "axial_section_loft"
        original_profile_warning = fit_limit is not None and max(forward, reverse) <= fit_limit
        if not report["acceptance"]["accepted"] and not (
            export["above_tolerance"] and (axial_warning or original_profile_warning)
        ):
            failed = [key for key in report["required_acceptance_checks"] if not report["acceptance"][key]]
            emit("section_fit_declined",
                 f"{label}: {', '.join(failed)} (maximum sampled deviation {max(forward, reverse):.4f} mm)")
            continue

        candidate.replace(output)
        construction_path = output.with_suffix(".construction.json")
        report.update(step=str(output), strategy="section_fit", criteria_policy="smooth_reconstruction",
                      strategy_options=options.model_dump(), construction_report=str(construction_path))
        if fit_limit is not None:
            report["fit_reference"] = "normalized original mesh"
            construction["fit_reference"] = report["fit_reference"]
            construction["max_sampled_profile_export_deviation_mm"] = fit_limit
        report["reconstruction"] = {
            "status": "ready" if report["acceptance"]["accepted"] else "above_tolerance",
            "strategy": "section_fit", "method": construction["strategy"],
            "message": label, "max_deviation_mm": target,
            "smooth_faces": report["step_quality"]["surface_type_counts"].get("bspline", 0),
            "retained_facet_source_union_area_pct": 0., "unresolved_source_area_pct": 0.,
        }
        report["download"] = classify(report)
        construction_path.write_text(json.dumps(construction, indent=2), encoding="utf-8")
        output.with_suffix(".evaluation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        if runtime is not None:
            runtime["validated_shape"] = serialized
        return report
    return None
