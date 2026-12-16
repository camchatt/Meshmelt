"""Reconstruct a countersunk through-hole on an admitted repaired working mesh."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import time

import numpy as np

from .cad_export import classify
from .rounded_stock import _boundary_mask, _noise_fit_passes
from .section_candidates import validate_candidate
from .validation import digest, validate


def try_countersunk_stock(mesh, source, output, options, emit, runtime, samples, original_profiles):
    """Use a verified repair before fitting and retain original-upload fidelity."""
    if original_profiles is None or mesh.euler_number != 0 or mesh.body_count != 1 or not mesh.is_volume:
        return None
    from .stock_surface_repair import build_solid, fit_supports

    source, output, original = Path(source), Path(output), Path(original_profiles)
    original_sha, working_sha = digest(original), digest(source)
    if original_sha == working_sha:
        return None
    started = time.perf_counter()
    predictor = runtime.get("boundary_predictor") if runtime is not None else None
    target = options.max_deviation_mm
    try:
        blocked, learned = _boundary_mask(mesh, predictor)
        tick = time.perf_counter()
        supports, construction = fit_supports(mesh, tolerance=target, blocked_adjacency=blocked)
        if supports is None:
            emit("countersunk_stock_declined", construction.get("reason", "Unsupported countersink"))
            return None
        shape = build_solid(supports)
    except (ValueError, RuntimeError, ArithmeticError, np.linalg.LinAlgError) as error:
        emit("countersunk_stock_declined", str(error))
        return None
    construction.update(
        strategy="countersunk_stock", bspline_source_area_pct=0.,
        learned_boundaries=learned, fit_and_build_seconds=time.perf_counter() - tick,
    )
    emit("countersunk_stock", "Checking exact STEP trims and fidelity to both repaired and original scan")
    with TemporaryDirectory(prefix="countersunk-stock-", dir=output.parent) as folder:
        candidate = Path(folder) / output.name
        tick = time.perf_counter()
        try:
            quality, serialized = validate_candidate(source, candidate, shape, construction, target, samples, require_exact=True)
            unmodified = validate(original, candidate, target, samples, upstream=construction,
                                  shape_reader=lambda _: serialized, reverse_budget=max(10000, samples + 1000))
        except (ValueError, RuntimeError, ArithmeticError, np.linalg.LinAlgError) as error:
            emit("countersunk_stock_declined", str(error))
            return None
        construction["serialization_and_fidelity_seconds"] = time.perf_counter() - tick
        if digest(original) != original_sha or digest(source) != working_sha:
            raise RuntimeError("Source geometry changed during countersink conversion")
        faces = quality["step_quality"]["surface_type_counts"]
        checks = quality["acceptance"]
        checks["supported_countersink_and_through_bore"] = (
            faces == {"plane": 6, "cone": 1, "cylinder": 1}
            and quality["step_quality"]["brep_closed_orientable_genus"] == 1
        )
        checks["original_upload_fit_within_target"] = unmodified["acceptance"]["sampled_fidelity_within_target"]
        required = [key for key in checks if key != "accepted"]
        checks["accepted"] = all(checks[key] for key in required)
        quality.update(
            original_upload_fidelity=unmodified["fidelity"],
            original_upload_validation={
                "source_sha256": original_sha, "step_sha256": quality["step_sha256"],
                "target_tolerance_mm": target, "samples": samples,
                "source_immutable": True, "passed": checks["original_upload_fit_within_target"],
            },
            required_acceptance_checks=required,
        )
        quality["download"] = classify(quality)
        if not quality["download"]["allowed"] or not _noise_fit_passes(quality["fidelity"], target) \
                or not _noise_fit_passes(unmodified["fidelity"], target):
            emit("countersunk_stock_declined", "Strict solid checks or bidirectional scan fit failed")
            return None
        candidate.replace(output)

    raw = output.with_suffix(".construction.json")
    construction["triangles"] = len(mesh.faces)
    quality.update(
        strategy="general_smooth", criteria_policy="smooth_reconstruction", step=str(output),
        strategy_options=options.model_dump(), construction_report=str(raw),
        total_seconds=time.perf_counter() - started,
        reconstruction={
            "status": "ready" if checks["accepted"] else "above_tolerance",
            "strategy": "general_smooth", "method": "countersunk_stock",
            "message": "Native planar stock with a measured countersunk through-hole",
            "smooth_faces": 2,
        },
    )
    raw.write_text(json.dumps(construction, indent=2), encoding="utf8")
    output.with_suffix(".evaluation.json").write_text(json.dumps(quality, indent=2), encoding="utf8")
    if runtime is not None:
        runtime["validated_shape"] = serialized
    return quality
