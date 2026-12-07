# Acceleration pilot — phase 1

## Decision

Defer a WebGPU conversion backend for now. The measured workloads do not justify
adding GPU dependencies, reduced-precision screening or another fallback path.
Keep the CPU authoritative and evaluate reuse of existing validation work first.
No GPU dependency, shader, GPU processing option or public speedup claim was
added. The published 0.1.1 release is unchanged by this development experiment.

This Windows host reports an NVIDIA GeForce RTX 4060 Laptop GPU and Intel UHD
Graphics. That is a hardware inventory, not a successful WebGPU adapter test.

## Detector screening measurements

`python -m scripts.benchmark_screening` traverses a bounded set of actual
detector seed groups and times the existing float64 `_screen_starts` function.
The input STL bytes are unchanged. Defaults used: 60 calls and a 15-second soft
budget. It records CPU timings and derived cylinder workloads in ignored
`data/` files; those arrays are not part of the source commit.

| Input | Traversal elapsed | Time in 60 screening calls | Largest point set | Largest axis set |
| --- | ---: | ---: | ---: | ---: |
| Authored drilled plate, 908 triangles | 0.504 s | 0.00325 s | 16 | 3 |
| Original bolt, 26,062 triangles | 1.036 s | 0.00376 s | 13 | 10 |

These are early seed batches, not a full detector profile or an end-to-end
conversion benchmark. They show that this proposed GPU target is very small in
the observed calls. GPU setup, dispatch, transfers and CPU verification would
have to fit within a few milliseconds merely to break even. Larger batches
could behave differently; this evidence does not establish that all possible
mesh screening workloads are unsuitable for GPUs.

## Validation measurements

An actual bolt validation profile measured approximately:

| Operation | Wall time |
| --- | ---: |
| Candidate proxy tessellation and extraction | 5.14 s |
| Point/mesh distances | 0.717 s |
| Exact surface-point evaluation | 1.71 s |
| STEP reading | 0.646 s |
| Volume checks | 1.08 s |

An existing libigl AABB query took about 0.443 seconds cold: roughly 0.409 seconds
to build the index and 0.0327 seconds to query it warm. Three repetitions on
plate and bolt workloads produced bit-identical distances, triangle IDs and
closest points when reusing the index. These stage measurements are machine-
and workload-specific, not general guarantees.

The useful reuse opportunity is larger than the distance kernel alone:
`validate` and the bolt's independent feature checks were tessellating the same
unchanged candidate with the same proxy deflection. Sharing immutable derived
proxy arrays and their AABB inside one job can remove that duplicate work.
Acceptance criteria, exact CAD operations, sampling seeds and tolerances remain
outside the optimization.

## Full bolt comparison

One paired source run used the identical original 26,062-triangle STL and
confirmed 1.5 mm pitch, 16 mm head diameter and 34.8 mm overall length:

| Path | Conversion wall time |
| --- | ---: |
| Baseline, repeated proxy/index work | 43.6270 s |
| Scoped proxy/index reuse | 38.5242 s |

Observed saving: **5.1029 seconds / 11.70%**. This is one paired run under that
machine's current load, not a general speed guarantee or a comparison against
the earlier 52.7-second run. Acceptance, full fidelity measurements, feature
evidence, STEP quality, native curve audit, topology audit, warnings and required
checks were exactly identical JSON sections. Independent STEP reimport and
material checks were retained.

The development path enables reuse only inside the current job, keyed by STEP
content hash and proxy deflection. Cache contents are derived arrays/search
structures, not edited CAD geometry, and are not serialized into the evaluation
report. The existing GPU promotion gate does not apply to this small CPU reuse
change, which adds no dependency or numeric approximation.

Validation: five new CPU index/cache tests plus the existing 24 regression tests
pass (29 total). They cover equality with the existing distance routine, owned
read-only snapshots, invalid inputs and cache invalidation. Full-pipeline raw
evidence remains in ignored `data/cpu-reuse-001/`; benchmark scripts require
explicit input/STEP/intent paths and avoid overwriting prior output directories.

## Reproduction and future GPU gate

Use the authored fixture or supply explicit source/STEP paths to the benchmark
scripts. Keep input hashes, settings and Python/library versions fixed. Runtime
data and user geometry stay outside Git. See the script help for output paths.

Resume the [WebGPU plan](WEBGPU-PLAN.md) only when a profile identifies a large,
parallel numeric stage after CPU reuse. Test one optional headless kernel,
retain float64 CPU refinement and final acceptance, and include setup,
transfers, verification, failure recovery and small-model regressions in the
comparison. The proposed GPU promotion gate remains 20% less end-to-end time on
a declared target workload; no such GPU result has been demonstrated here.
