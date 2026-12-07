# 0.1.2 preliminary

This release reuses the immutable per-job fine surface proxy and CPU libigl AABB
between numerical validation and known-dimension bolt feature checks. It keeps
the same samples, formulas, independent OCP material/dimension checks, acceptance
criteria and exported warnings. It adds no GPU compute code or dependency.

One paired original-bolt run measured 43.6270 s without reuse and 38.5242 s with
reuse, a 5.1029 s (11.70%) reduction. Acceptance, fidelity, feature evidence, STEP
quality, numerical curve audit, topology audit, warnings and required checks were
exactly identical. This is one paired result, not a universal speed guarantee.

Third-party versions and materials are unchanged from 0.1.1. The binary includes
the original `MeshToCAD-0.1.1-preliminary-third-party-sources.zip`, SHA256
`4834f58e3d4e8ca4f9b00e611450b921e23b1765f3aad8f5e2a566c58626a454`.
It is deliberately not renamed or represented as newly generated upstream source.

The five CPU reuse tests, additional parametric fixture test and 24 existing
regressions pass (30 total). The frozen application smoke and source/license
inventory audits pass. The actual original-bolt frozen worker completed conversion
in 38.2932 s and prepare/conversion/preview in 49.2502 s, with unchanged source and
all eight numerical report sections exactly equal to the baseline. Final artifact
and sanitized validation records accompany this document. The public 0.1.2
download was fully retrieved and its size/SHA256 verified. Human visual review
remains pending; automated checks do not replace that review.

The [mechanical benchmark set](../../../benchmarks/README.md) records fourteen
source runs, including the planar-part acceptance limitation and open-mesh control.

## Reproduction

Use Windows, the pinned Python/build requirements, MSVC Build Tools and a
matching Cython installation. Build the canonical frontend with `npm ci` and
`npm run build`; previously installed identical locked dependencies may be
copied into the ignored `frontend/node_modules` directory for an offline build.

From the app root, initialize `vcvars64.bat`, then run:

```text
python packaging/windows/compile_native.py
python -m PyInstaller --noconfirm packaging/windows/MeshToCAD.spec
python packaging/windows/restore_release_materials.py --sources <reviewed-0.1.1-source-zip>
python packaging/windows/check_release_utf8.py dist/MeshToCAD
python packaging/windows/verify_release.py --profile <new-validation-profile>
python packaging/windows/verify_cpu_release.py --exe dist/MeshToCAD/MeshToCAD.exe --source <immutable-original-bolt.stl> --reference-report <baseline-report.json> --output <new-output-directory> --intent-json <confirmed-dimensions-json>
python packaging/windows/audit_release.py dist/MeshToCAD --output <audit-report.json>
python packaging/windows/package_release.py
```

The last command refuses to overwrite an existing 0.1.2 binary artifact. Keep
benchmark inputs/results and prior releases immutable. Neither source captures
nor the release require publishing private geometry or application source.
