# STEP download review

Finished generated STEP candidates remain downloadable when a quality gate fails.
The warning names each failed or unverified check and offers **Download STEP
anyway**. Acceptance, reconstruction selection and geometry checks stay intact.
Running, failed and cancelled workers cannot expose potentially partial files.

The mesh viewport shows original and cleaned face counts, labeled as triangles.
The BRep header uses the final CAD topology face count rather than preview
triangles. STEP responses use `<original-stem>_meshmelt.step`; the internal
artifact remains `candidate.step`.

## Source review boundary

This branch ports the application changes onto GitHub main `9689633fa33dde6d40d2facfe766ee4f5d06222e`.
It preserves that main branch's newer workbench, cancellation, dense-fit handling,
and geometry modules. The strict export-validation predicate remains available
through its compatibility alias; actual candidate downloads use a separate policy.
No geometry files, dependency changes or unrelated local edits are included.

## Validation

The isolated source port passes the focused candidate-download, conversion-route,
intent and worker tests. Its frontend is rebuilt separately from the prior ZIP.

The prior private portable review passed 32 application tests, 12 packaging tests,
a frontend build, and frozen startup/HTTP/worker smoke with developer Python and
PATH dependencies removed. The preserved SONOFF candidate downloaded unchanged,
with the exact failed edge-to-surface check, `sonoff_ultra_meshmelt.step`, and face
counts 6,100 original / 6,100 cleaned / 847 CAD. A fresh plate conversion passed
with 7 CAD faces. See [portable-evidence.json](portable-evidence.json).

## Portable artifact provenance

The already-created ZIP is a **local review artifact**, not a GitHub release:
`Meshmelt-0.1.13-rc.26-download-review.1-preliminary-portable-Windows-x64.zip`.
SHA256: `1631a0093de8135d19040553912d9a97fe29a5d90e2e2265f3481c33dbb65c71`.
Its executable was compiled with bounded application patches over the separately
verified `0.1.13-rc.26-trim-test.1` runtime. Its geometry modules were preserved.
The ZIP includes its exact patch sources and build manifest under `review-source/`
and `REVIEW-BUILD-MANIFEST.json`.

**That ZIP was not built from this current-main source port.** Its earlier UI and
baseline identity remain explicit; this branch is the architect's source review
of the same requested behavior. Do not infer byte-for-byte package reproduction
or full canonical geometry qualification from the source-port checks.

The bounded build recipe is [scripts/build_step_download_review.py](../../../scripts/build_step_download_review.py).
Build `frontend/dist` first, then supply `--base-folder`, a fresh `--output`, and a
unique `--version`. It requires the verified trim-test executable hash and keeps
its other frozen modules intact. Package a new review with the existing
`packaging/windows/package_release.py` tool. A new build from this branch will
have its own identity and needs its own frozen smoke checks.

No ZIP, executable, user model, runtime profile or customer geometry is committed.
This push does not publish a release or update the installed app or website.
