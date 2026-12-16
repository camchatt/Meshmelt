"""Bounded native Smooth candidate for single round features on planar stock."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import shutil
import time

import numpy as np

from .cad_export import classify
from .section_candidates import validate_candidate
from .validation import digest, validate


def _boundary_mask(mesh, predictor):
    if predictor is None:
        return None, {"enabled": False, "inference_seconds": 0.0}
    started = time.perf_counter()
    result = predictor(mesh)
    pairs = np.asarray(result["triangle_pairs"], dtype=int)
    predicted = np.asarray(result["decisions"]["learned"], dtype=bool)
    adjacency = np.asarray(mesh.face_adjacency, dtype=int)
    if pairs.shape != adjacency.shape or predicted.shape != (len(adjacency),):
        raise ValueError("Local boundary predictor returned inconsistent adjacency")
    if np.any((pairs < 0) | (pairs >= len(mesh.faces))):
        raise ValueError("Local boundary predictor returned invalid face indices")
    if not np.array_equal(np.sort(pairs, axis=1), np.sort(adjacency, axis=1)):
        # Accept permuted rows only when the prediction covers exactly the same mesh graph.
        n = len(mesh.faces)
        pairs = np.sort(pairs, axis=1)
        adjacency = np.sort(adjacency, axis=1)
        left = pairs[:, 0] * n + pairs[:, 1]
        right = adjacency[:, 0] * n + adjacency[:, 1]
        order = np.argsort(left)
        if not np.array_equal(left[order], np.sort(right)):
            raise ValueError("Local boundary predictor used a different mesh graph")
        predicted = predicted[order[np.searchsorted(left[order], right)]]
    return adjacency[predicted], {
        "enabled": True,
        "inference_seconds": time.perf_counter() - started,
        "marked_adjacency": int(predicted.sum()),
        "threshold": result.get("learned_threshold"),
    }


def _noise_fit_passes(fidelity, target):
    """Allow sampled noise tails while requiring the bulk of both surfaces to fit."""
    keys = ("mesh_to_step_proxy", "step_surface_to_mesh")
    return all(fidelity[key]["p95_mm"] <= target and fidelity[key]["max_mm"] <= 3.5 * target
               for key in keys)


def try_rounded_stock(mesh, source, output, options, emit, runtime, samples, original_profiles):
    from .rounded_stock_fit import build

    if len(mesh.faces) < 512 or mesh.euler_number != 2 or not mesh.is_volume:
        return None
    predictor = runtime.get("boundary_predictor") if runtime is not None else None
    start = time.perf_counter()
    before = digest(source)
    original = Path(original_profiles) if original_profiles is not None else source
    original_before = digest(original) if original != source else before
    target = options.max_deviation_mm
    try:
        blocked, learned = _boundary_mask(mesh, predictor)
        tick = time.perf_counter()
        shape, construction = build(mesh, target, blocked_adjacency=blocked)
    except (ValueError, RuntimeError, ArithmeticError, np.linalg.LinAlgError) as exc:
        emit("rounded_stock_declined", str(exc))
        return None
    if shape is None:
        if predictor is not None:
            emit("rounded_stock_declined", construction.get("reason", "unsupported round feature"))
        return None
    construction.update(strategy="rounded_stock", bspline_source_area_pct=0.,
                        learned_boundaries=learned, fit_and_build_seconds=time.perf_counter() - tick)
    emit("rounded_stock", "Checking shared analytic trims and bidirectional scan fidelity")
    output = Path(output)
    with TemporaryDirectory(prefix="rounded-stock-", dir=output.parent) as directory:
        candidate = Path(directory) / output.name
        validation_start = time.perf_counter()
        try:
            quality, serialized = validate_candidate(source, candidate, shape, construction, target, samples, require_exact=True)
            if original != source:
                original_quality = validate(original, candidate, target, samples, upstream=construction,
                                            reverse_budget=max(samples + 1000, 10000))
                quality["original_upload_fidelity"] = original_quality["fidelity"]
                quality["original_upload_validation"] = {
                    "source_sha256": original_before, "step_sha256": quality["step_sha256"],
                    "target_tolerance_mm": target, "samples": samples,
                    "passed": original_quality["acceptance"]["sampled_fidelity_within_target"],
                }
                quality["acceptance"]["original_upload_fit_within_target"] = original_quality["acceptance"]["sampled_fidelity_within_target"]
        except (ValueError, RuntimeError, ArithmeticError, np.linalg.LinAlgError) as exc:
            emit("rounded_stock_declined", str(exc))
            return None
        construction["serialization_and_fidelity_seconds"] = time.perf_counter() - validation_start
        if digest(source) != before or (original != source and digest(original) != original_before):
            raise RuntimeError("Input changed during rounded stock conversion")
        checks = quality["acceptance"]
        required = [key for key in checks if key != "accepted"]
        checks["accepted"] = all(checks[key] for key in required)
        quality["required_acceptance_checks"] = required
        quality["download"] = classify(quality)
        if not quality["download"]["allowed"]:
            return None
        if not all(_noise_fit_passes(fidelity, target) for fidelity in (
            quality["fidelity"], quality.get("original_source_fidelity", quality["fidelity"])
        )):
            emit("rounded_stock_declined", "Bulk bidirectional support exceeds the fit target")
            return None
        # Raw checked bytes are preserved. Never substitute an in-memory repaired shape.
        shutil.move(candidate, output)

    construction_path = output.with_suffix(".construction.json")
    construction["triangles"] = len(mesh.faces)
    quality.update(
        step=str(output), strategy="rounded_stock", criteria_policy="smooth_reconstruction",
        strategy_options=options.model_dump(), construction_report=str(construction_path),
        total_seconds=time.perf_counter() - start,
    )
    quality["reconstruction"] = {
        "status": "ready" if checks["accepted"] else "above_tolerance",
        "strategy": "rounded_stock",
        "message": "Native planar stock and a fitted analytic round feature",
        "smooth_faces": sum(count for kind, count in quality["step_quality"]["surface_type_counts"].items() if kind != "plane"),
    }
    if runtime is not None:
        runtime["validated_shape"] = serialized
    construction_path.write_text(json.dumps(construction, indent=2), encoding="utf8")
    output.with_suffix(".evaluation.json").write_text(json.dumps(quality, indent=2), encoding="utf8")
    return quality
