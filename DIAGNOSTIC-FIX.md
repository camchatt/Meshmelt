# Timeout and diagnostic logging fix

The original local supervisor killed every job at 900 seconds. The windowless
worker also routed Python stdout to `worker-python.log`, while the UI downloads
`worker.log`. This hid useful diagnostic output from the downloaded log.

`MESH_TO_CAD_JOB_TIMEOUT_SECONDS` now controls the deadline. The default is 3600
seconds; set it to `0` to disable the deadline. Invalid negative or nonfinite
values fail explicitly. Set the variable before starting the application.

The single downloadable `worker.log` now retains timestamped stage transitions,
unbuffered Python output, supervisor heartbeats, exit codes, timeout stage details
and errors. Heartbeats show elapsed time and the last stage, not a fabricated
completion percentage. Stage hooks cover actual surface segmentation passes and
BRep boundary, edge, face and sewing operations. Native kernel output is still
subject to that native library's own buffering.

Tests: run `python -m unittest test_worker_process -v` using the converter's
Python 3.12 environment. Four tests exercise configuration validation, actual
subprocess timeout/output retention, disabled deadline/exit logging, and frozen
worker missing-stream routing. Source bytecode compilation also passed.

For a development rerun from this isolated tree, set
`MESH_TO_CAD_RESOURCE_ROOT` to the absolute path of this directory, then run
`python -u diagnose_bolt.py`. It uses the original `Downloads/Bolt_Test.stl`,
smooth analytic mode and the existing 0.01 mm-assumed tolerance. It never changes
the uploaded file or silently rescales STL coordinates. Artifacts are written
under `validation/bolt-jobs` as new source and candidate jobs.

The exact input has 26,062 triangles and is a closed orientable genus-zero mesh
by incidence checks. Its coordinate bounds are only about 0.0524934 by 0.0524934
by 0.1141732; STL has no unit metadata. The physical units require user intent.
The initial rerun reached `segment_pass1` immediately and continued producing
many torus hypotheses. This isolates the early expensive stage to curved-surface
segmentation, before any BRep construction. It is not evidence of a completed or
accepted conversion. Inspect the job's current metadata and durable log for the
final run outcome.

Conversion uses the analytic surface detector and the selected Smooth or Strict
policy. API requests reject unsupported options. Reports list the required
acceptance checks, including recovered curved geometry, solid validity, topology,
source integrity and sampled fidelity. A valid solid alone does not establish a
useful reconstruction; inspect face counts, curved-face area and retained source
patch metrics alongside those geometric checks.
