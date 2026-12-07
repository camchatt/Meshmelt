# Optional WebGPU compute plan

Status: proposal; no GPU conversion backend has been implemented or enabled.

Phase 1 has been measured. See [acceleration results](ACCELERATION-RESULTS.md):
GPU screening is deferred for the observed tiny batches; scoped CPU proxy/index
reuse saved 5.1 seconds in one full bolt pair with identical geometry outcomes.
The remaining GPU stages below are conditional future work.

## Recommendation

First profile and reuse existing CPU work. Then prototype one batched numeric
kernel in the isolated Python geometry worker using optional **wgpu-py /
wgpu-native**. Keep CPU float64 refinement, Open CASCADE construction, topology
checks and final acceptance authoritative. Do not replace the CAD kernel or
rewrite the app around a browser GPU renderer.

The current R3F/Three viewport already uses GPU rendering. Conversion runs in
Python subprocesses. The desktop app opens the user's default browser, rather
than shipping a pinned Chromium runtime. Moving compute into that tab would add
browser availability, transfer and tab-lifetime dependencies to a local job.
wgpu-py supports headless compute, so a canvas and browser event loop are not
needed. This remains local, open-source and replaceable, without a paid API.
See [wgpu-py setup](https://wgpu-py.readthedocs.io/en/stable/start.html),
[offscreen execution](https://wgpu-py.readthedocs.io/en/stable/guide.html#offscreen)
and its [BSD license](https://raw.githubusercontent.com/pygfx/wgpu-py/main/LICENSE).

## What the measurements say

The original 26,062-triangle bolt took 52.7 seconds in the final source run;
the frozen conversion took 53.9 seconds. Prepare, conversion and preview together
took 72.2 seconds. Stage timestamps suggest roughly 21 seconds of native CAD
construction and 13 seconds of initial validation. These are observations from
one model and machine, not a detailed profile or a general performance promise.
Thread recognition itself was about two seconds, so accelerating it alone would
save little total time on this case.

An end-to-end estimate must include all costs:

`new time = unchanged CPU/kernel time + GPU stage time + transfer/setup/readback + CPU verification`

GPU acceleration will not make an unsuitable reconstruction useful, reduce CAD
face count automatically, repair missing evidence or remove STEP interoperability
requirements. The preliminary-release constraints remain in force.

## Work order

| Stage | Concrete work | Decision gate |
| --- | --- | --- |
| 1. Baseline | Time screening, nonlinear fits, section generation, BVH build/query, meshing, exact checks, STEP I/O and preview separately. | Identify a large, parallel numeric stage before adding a dependency. |
| 2. CPU reuse | Reuse immutable proxy arrays and libigl AABB structures across repeated distance queries; avoid repeated STEP reads and tessellation where the shape/deflection is unchanged. | Keep measurable wins with identical geometric outcomes, even if GPU work stops here. |
| 3. One GPU pilot | Batch independent axis/candidate residuals and reductions around `mesh2cad.fit._screen_starts`. Return ranked candidates for CPU float64 refinement. | Include setup, transfers, readback and verification in the timing. Avoid tiny per-seed dispatches. |
| 4. Conditional expansion | Consider `thread_analysis.radial_sections` only if profiling justifies it; consider validation spatial queries only after assessing existing accelerated implementations. | No brute-force point-by-triangle all-pairs kernel or speculative BVH rewrite. |
| 5. Product integration | Keep an internal experimental backend switch initially. Add automatic hardware selection only after correctness, fallback and packaging gates pass. | No public speed claim or default GPU mode before evidence. |

Relevant source boundaries:

- `mesh2cad/fit.py`: candidate screening versus nonlinear refinement.
- `recovery/thread_analysis.py`: section/intersection and periodic reductions.
- `recovery/validation.py`: distance query setup and repeated queries.
- `recovery/surface_proxy.py`: immutable derived mesh/proxy buffers.
- `converter_app/services/mesh_jobs.py`: supervised worker boundary and job logs.
- `recovery/bolt_recovery.py`, `thread_kernel.py`, `occ_tools.py`: preserve the
  deterministic CPU CAD and numerical-audit path.

## Numerical and failure contract

WGSL has runtime `f32` and optional `f16`, without portable `f64`. This is a real
constraint for CAD coordinates and small tolerances, not a reason to loosen
acceptance. Keep source coordinates in CPU float64, construct centered/scaled
derived GPU buffers, and retain the exact transform. CPU recomputes ambiguous
scores, performs final fitting and decides stable candidate ordering. A GPU
screen must not silently discard a plausible candidate near a threshold.
See [WGSL scalar types](https://gpuweb.github.io/gpuweb/wgsl/#scalar-types).

Use an optional backend boundary with CPU and GPU implementations of the same
bounded numeric operation. Import/initialize the GPU dependency lazily. Missing
adapters, unsupported limits, allocation failures, device loss, non-finite
results or failed cross-checks trigger a logged CPU rerun of the affected stage.
Do not make software GPU emulation the fallback. Never accept a partial GPU
result or overwrite source/candidate history. Cache only derived immutable data
by input hash, frame, parameters and implementation version.

Record backend, adapter model/backend, shader version, input hash, stage timings
and fallback reason in local diagnostics. No automatic telemetry or extra
machine identifiers are needed. Pin the dependency and audit its bundled native
libraries, notices and platform requirements before shipping.

If browser compute is later required, feature-detect `navigator.gpu`, use a
worker, test actual capabilities and handle device loss. Localhost is a
potentially trustworthy origin, but a browser opening successfully does not
establish WebGPU support. See the [WebGPU specification](https://www.w3.org/TR/webgpu/)
and [secure-context guidance](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Secure_Contexts).

## Benchmark and release gates

Use fixed input hashes, settings and sampling seeds for the authored plate,
original bolt, reduced bolt and parametrically generated ground-truth fixtures.
Add large numeric workloads to measure GPU suitability without claiming those
models necessarily yield useful BReps. Cover discrete/integrated GPUs and a
machine with no usable adapter. Run cold and warm repetitions and record memory,
transfer costs, initialization, cancellation and viewport responsiveness.

Proposed promotion threshold: at least **20% less total time on a declared target
workload**, with no material small-model regression. This is an experiment gate,
not a promised speedup. Require unchanged acceptance outcomes, topology, source
hashes and feature survival, plus bounded numeric differences checked against
CPU ground truth. Test device loss and memory pressure deliberately. Stop or
retain CPU-only improvements if transfer costs and CPU verification erase the
gain. Do not increase timeouts or weaken geometry criteria to make a GPU result
appear successful.

The first deliverable would be a profile report, a CPU-reuse comparison and one
optional batched-screening prototype. A full GPU converter is outside this plan.
