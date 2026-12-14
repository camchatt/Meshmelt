# Meshmelt - 0.1.13-rc.23 preview


<picture><source media="(prefers-color-scheme: dark)" srcset="brand/meshmelt-logo-reversed.png"><img src="brand/meshmelt-logo.png" width="480" alt="Meshmelt"></picture>

**Turn supported meshes into usable CAD, locally on Windows.** Meshmelt is a free,
source-available app for inspecting and cleaning mesh files, then attempting to recover
CAD surfaces for STEP export. It works best with clean, closed mechanical parts
with recognizable planes and curves.

This is preliminary software. Some details may stay faceted, smooth fitting may
change dimensions, and some models will not convert. Meshmelt does not restore the
original CAD sketches, feature tree or design history.

[Download for Windows](https://labs.camchatt.com/#download) ·
[Previous 0.1.12 release and checksums](https://github.com/camchatt/Meshmelt/releases/tag/v0.1.12) ·
[Report a problem](https://github.com/camchatt/Meshmelt/issues) ·
[License](LICENSE.md)

## What you can do

- **Open STL, OBJ or 3MF meshes** and inspect their dimensions, triangle count and
  geometry health in a 3D viewer.
- **Clean a copy of a mesh** with the available bounded repairs, then download a
  cleaned STL. Large openings and ambiguous nonmanifold regions may remain
  unresolved; cleanup does not guarantee CAD conversion or printability.
- **Attempt CAD reconstruction** using general surface fitting or supported smooth
  shell and mechanical-feature methods. Compare the source with the candidate and
  inspect its CAD faces, measurements and warnings.
- **Download generated STEP candidates**, for use in a STEP-capable CAD program.
  Finished candidates remain downloadable when quality checks fail, with a warning
  naming each failed or unverified check. Acceptance results stay unchanged; inspect
  warning downloads before use. Incomplete or failed processing keeps diagnostics
  but does not offer potentially partial STEP files.
- **Download reports and logs** to understand what happened. Original uploads are
  preserved; model processing runs on your computer, with no account, cloud upload
  or AI provider required.

Meshmelt currently does **not** import STEP or Rhino 3DM, or export IGES, BREP or
3DM. OBJ materials/textures and 3MF slicer settings are not imported. STL and OBJ
coordinates are assumed to be millimetres; 3MF units and build transforms are
applied. See [import and cleanup details](docs/MESH-IMPORT-REPAIR.md).

## Get the Windows app

1. Download the **Windows x64 portable ZIP** from the
   [website](https://labs.camchatt.com/#download).
2. Compare its SHA-256 with the release checksum, then use Windows **Extract All**
   to extract the **entire ZIP** into a writable folder.
3. Open **`Meshmelt.exe`**. Keep `_internal`, `licenses` and the other bundled files
   beside it. `START-HERE.html` also contains launch instructions.
4. The app opens its local workbench in your default browser. Use **Quit app** to
   stop the local service when finished; closing the browser tab alone leaves it
   running.

No separate Python, Node.js or CAD installation is needed to run this download.
The preliminary executable is unsigned. Existing local projects and logs retain
the `%LOCALAPPDATA%\MeshToCAD` folder for compatibility.

## Try your first conversion

1. Choose **Try bolt sample** to explore the interface, or **Open mesh** to select
   an STL, OBJ or 3MF file. Review the mesh inspection and cleanup report.
2. Choose **Smooth analytic** or **Strict mesh fidelity**. Keep **Auto** as the
   recovery method unless you know a supported specialized method fits your part.
3. For a supported threaded part, enter the confirmed pitch, head diameter and
   overall length when requested. These dimensions are not inferred guarantees.
4. Select **Convert to STEP** and allow processing to finish. Compare the original
   and candidate, inspect the warnings and measured deviations, and check critical
   dimensions and fit in your CAD program.
5. Download STEP only when the candidate passes its applicable checks. Downloading
   a cleaned STL is a separate action and does not mean CAD acceptance passed.

Opening another mesh replaces the active workspace. Original uploads remain saved
locally. Review exports before manufacturing or relying on their dimensions.

## Smooth dome height adjustments

Select **Smooth analytic -> Smooth dome reconstruction** for supported closed annular-grid domes. The new height control regenerates the smooth cap while preserving its footprint and skirt. For the included coarse irregular dome, select the explicit **0.4 mm** target; sampled baseline deviation is about **0.31 mm**. This is a bounded reconstruction family, not arbitrary freeform recovery. See [RC18 release notes](docs/releases/0.1.13-rc.18.md).

## Smooth dome height adjustments

Select **Smooth analytic -> Smooth dome reconstruction** for supported closed annular-grid domes. The new height control regenerates the smooth cap while preserving its footprint and skirt. For the included coarse irregular dome, select the explicit **0.4 mm** target; sampled baseline deviation is about **0.31 mm**. This is a bounded reconstruction family, not arbitrary freeform recovery. See [RC18 release notes](docs/releases/0.1.13-rc.19.md).

## Smooth dome height adjustments

Select **Smooth analytic -> Smooth dome reconstruction** for supported closed annular-grid domes. The new height control regenerates the smooth cap while preserving its footprint and skirt. For the included coarse irregular dome, select the explicit **0.4 mm** target; sampled baseline deviation is about **0.31 mm**. This is a bounded reconstruction family, not arbitrary freeform recovery. See [RC18 release notes](docs/releases/0.1.13-rc.20.md).

## Choose a recovery mode

| Mode | What to expect |
|---|---|
| **Smooth analytic** | Fits supported surfaces and features. It can produce smoother CAD but may change dimensions or retain faceted details. Auto chooses among the supported reconstruction paths after checking the uploaded geometry. |
| **Strict mesh fidelity** | Uses the existing 0.01 mm mesh-fidelity target and keeps planar source patches where needed. Detailed meshes can produce many CAD faces. |

Specialized smooth reconstruction uses a separately declared deviation target,
defaulting to **0.1 mm**; the measured joint method caps its target at **0.05 mm**.
General fitting and strict recovery retain their **0.01 mm** target. These are
checks/targets, not guaranteed accuracy or manufacturing tolerances. Measurements
are sampled rather than certified global error bounds. A valid closed solid is
not proof that the model is accurate or convenient to edit.

## Current limits and practical bottlenecks

| Item | Current restriction |
|---|---|
| File upload | **50 MiB** (52,428,800 bytes) |
| Import and cleanup | Up to **2,000,000 input triangles** |
| CAD conversion | Up to **500,000 input triangles** |
| Output CAD faces | No separate fixed numeric cap; memory, processing time and the receiving CAD program still impose practical limits |

**Input mesh triangles and output CAD faces are different counts.** There is no
5,000-triangle input requirement. The upper limits are processing safeguards,
not promises that a model will convert. Above 500,000 triangles, reduce a **copy**
externally before conversion; excessive reduction can erase useful detail.

Expect limitations with noisy scans, organic shapes, missing geometry and
unsupported threads. Specialized shell and joint reconstruction cover bounded
shape families, rather than arbitrary feature recognition. Planar parts use their separate planar-source-fidelity acceptance policy. A compact output is not
guaranteed: one recorded curved shell has five smooth main skins but **22,119 CAD
faces** across the whole hybrid result.

If Rhino splits a large STEP result, check its optional **2,000-face STEP
surface-joining limit**. Disable it or raise it above the output face count. That
is a CAD-reader setting, separate from Meshmelt's input limit.

## How long does it take?

Processing time depends on the geometry and reconstruction method. Recorded tests
range from a few seconds for simple mechanical parts to several minutes for more
involved models. **Triangle count and CAD face count alone do not predict runtime.**

| Historical example | Input triangles | Output CAD faces | Recorded time and scope |
|---|---:|---:|---|
| Through-hole block | 908 | 7 | 2.85 s, historical smooth-conversion benchmark |
| Stepped shaft | 2,012 | 5 | 3.03 s, historical smooth-conversion benchmark |
| Four-hole plate | 2,796 | 10 | 9.39 s, historical smooth-conversion benchmark |
| Supported socket joint | 32,880 | 35 | 81.98 s, reconstruction and validation only |
| Curved shell (hybrid result) | 42,418 | 22,119 | 124.28 s, reconstruction and validation only; about 141 s including final preview |

These are individual historical runs, **not fresh benchmarks of RC18 or runtime
guarantees**. The larger examples exclude prior import/cleanup; the listed 81.98 s
and 124.28 s also exclude final preview. Different methods and checks were used,
so the rows are not an end-to-end speed ranking. See the
[small-part benchmark methodology](benchmarks/README.md) and
[detailed capabilities, recorded results and limits](docs/CAPABILITIES-AND-LIMITS.md).

## What makes supported conversions practical?

Surface fitting groups triangles into planes and curved surfaces where possible.
Supported shell reconstruction can smooth large skins while retaining uncertain
or faceted detail. Supported mechanical methods rebuild bounded thread and joint
features using measured parameters. Thread-surface consolidation reduced one
recorded bolt from 571 to 563 CAD faces, but that did not remove its remaining
mesh-fidelity error.

CPU geometry/index reuse, lighter previews and bounded validation sampling reduce
some processing work. **GPU conversion is not implemented.** None of these
improvements bypasses the input limits or restores original CAD history.
[Read the technical details and accuracy caveats](docs/CAPABILITIES-AND-LIMITS.md).

## About this release and source

Version **0.1.13-rc.23** adds Lotus Petal and Twisted Flower Vase sample models with downloadable reference STEP files. It also includes RC22's live progress, refresh behavior and Smooth Auto support for valid, above-tolerance axial lofts. Approved artwork is retained in `brand/`.
The name changed from Mesh to CAD in 0.1.11; internal storage identifiers remain compatible.

The application source is publicly available for inspection. See [LICENSE.md](LICENSE.md)
for application and component terms. The vendored mesh2cad engine is MIT-licensed,
and separately licensed components retain their own terms. The ZIP includes
credited libraries, notices and required corresponding source materials. See [licensing](LICENSE.md)
and [source provenance](docs/SOURCE-SYNC.md).

The remaining sections are for people who want to run, test or rebuild the source.
Windows ZIP users do not need these steps.

## Source setup

Use Windows x64, Python 3.12 and Node.js. From this directory:

```powershell
git clone https://github.com/camchatt/Meshmelt.git
cd Meshmelt
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r packaging/windows/requirements-build.lock.txt
npm --prefix frontend ci
npm --prefix frontend run build
python -m scripts.dev_server
```

The developer UI listens only on `http://127.0.0.1:50631`. Its data is under
`data/`, which is ignored by Git. No AI provider or cloud processing is needed.
The vendored `mesh2cad/` engine includes local detection changes; its upstream
MIT license is in `LICENSES/MESH2CAD-MIT.txt`.

## Checks

```powershell
python -m unittest test_conversion_route test_intent_pipeline test_worker_process test_segment_reuse test_thread_recovery recovery.test_browser_edges
python -m unittest discover -s packaging/windows -p test_desktop.py
python -m unittest discover -s tests -p test_cpu_distance_index.py
python -m unittest discover -s tests -p test_mechanical_benchmarks.py
```

Topology function tests in `recovery/test_topology_audit.py` also work with
pytest when it is available. Geometric fixtures are generated parametrically;
the small authored STL is intentionally tracked with its MIT license and
provenance. User models, rejected candidates, build outputs and upstream binary
archives are not part of this source commit.

## Windows release build

Use the **x64 Native Tools Command Prompt for Visual Studio 2022 Build Tools**
with the Python environment activated. After building the frontend:

```powershell
New-Item -ItemType Directory -Force data/release-materials | Out-Null
Invoke-WebRequest "https://github.com/camchatt/Meshmelt/releases/download/v0.1.10/MeshToCAD-0.1.10-preliminary-portable-Windows-x64.zip" -OutFile "data/release-materials/MeshToCAD-0.1.10-preliminary-portable-Windows-x64.zip"
# Optional: compile native extensions (Python modules also work).
# python packaging/windows/compile_native.py
python -m PyInstaller --noconfirm packaging/windows/Meshmelt.spec
python packaging/windows/restore_release_materials.py --archive data/release-materials/MeshToCAD-0.1.10-preliminary-portable-Windows-x64.zip
python packaging/windows/verify_release.py --folder dist/Meshmelt --profile data/frozen-verified --expected-version 0.1.12 --startup-only
python packaging/windows/audit_release.py dist/Meshmelt --output data/content-audit.json
python packaging/windows/package_release.py --folder dist/Meshmelt --sources dist/Meshmelt/third-party-sources/MeshToCAD-0.1.10-preliminary-third-party-sources.zip --version 0.1.12-rebuilt
```

Obtain the exact 0.1.10 portable ZIP from the immutable release asset:
[MeshToCAD-0.1.10-preliminary-portable-Windows-x64.zip](https://github.com/camchatt/Meshmelt/releases/download/v0.1.10/MeshToCAD-0.1.10-preliminary-portable-Windows-x64.zip).
Pass that local file to `--archive`. The restoration tool verifies its pinned
SHA-256 from the [0.1.10 manifest](docs/releases/0.1.10/release-manifest.json),
checks both dependency lockfiles, and copies only notices/licenses and the
expanded corresponding-source companion. It preserves your freshly built EXE.
It never downloads from a mutable website alias. Keep a local copy for offline
reproduction; restoration itself needs no network or credentials.

The 0.1.10 companion retains the older native-library sources and adds CasADi,
GCC/MinGW runtimes and exact build recipes. Changing dependencies requires a new
inclusion/license/source review. Historical `prepare_notices.py` and
`remediate_release_materials.py` are not the current fresh-checkout workflow.
A local rebuild is labelled `0.1.12-rebuilt` above to distinguish it from the
published artifact; native builds are not claimed to be bit-reproducible.

See the [0.1.1 review](docs/releases/0.1.1/REVIEW.md) for identified redistribution
corrections and validation limits. Third-party source archives remain outside
Git and are included in the portable distribution. The hosted marketing site is maintained separately in Lovable.

## Optional acceleration research

The [WebGPU plan](docs/WEBGPU-PLAN.md) remains conditional. Phase 1 measured tiny
screening batches and validated scoped CPU proxy/index reuse instead; see the
[results and limits](docs/ACCELERATION-RESULTS.md). GPU conversion has not been
implemented. The validated CPU reuse is packaged in the
[0.1.2 preliminary release](docs/releases/0.1.2/README.md), now published with a
verified download checksum. No GPU speedup is claimed.

The [mechanical benchmark set](benchmarks/README.md) records accepted parts and known limitations. Entirely planar parts currently fail the recovered-curve acceptance gate.


## BRep flank support composition

The known-dimension workflow composes compatible final flank supports and applies
bounded C1 profile-knot rounding, preserving the original head, recess and
transition. Unsupported composition retains the original valid CAD geometry
with an explicit report. The [0.1.3 record](docs/releases/0.1.3/README.md) includes
Rhino verification, measured deviations and the roughly two-minute runtime
tradeoff. This is separate from the rejected transition-loft experiment.

# Meshmelt 0.1.13-rc.20 preview

Adds smooth source-derived recovery of supported Z-axis stepped shafts, full tori, round bosses on rectangular stock, and drilled plates. These reconstruct as genuine cylinders, torus surfaces and planes instead of source-faceted fallback. The five recorded original meshes produce 7, 5, 1, 8 and 3 smooth CAD faces (plate, shaft, ring, boss mount, irregular dome).

Select Smooth mechanical primitives, or let Auto recognize a supported family. Optional bore diameter and torus major-radius controls regenerate CAD from the original mesh. Smooth dome reconstruction retains its real height control. These are bounded geometry families, not arbitrary scan/freeform or CAD-history recovery.

Valid CAD above the requested fit target can now be downloaded with a clear warning. Acceptance remains false when the fit target fails. The app displays measured mesh-to-CAD and CAD-to-mesh deviations and a Download STEP (above tolerance) button. A valid smooth candidate is not silently replaced by facets merely because its fit target fails. Solid, exact serialized STEP, topology, source integrity and other non-fit failures still block download. Intentional feature topology changes require an explicit matching design-topology check.

The original irregular dome measures about 0.31 mm sampled baseline deviation. At a 0.1 mm target it remains valid downloadable smooth CAD with a warning; a 0.4 mm target is an explicit looser fitting choice. Measurements are sampled rather than certified global bounds. Check dimensions and the edits you need before use.

The Windows app performs conversion locally. No external Python, cloud account or AI provider is required. Private learning/training modules, research datasets and checkpoints are excluded. Existing third-party licences, notices and dependency corresponding sources remain included.

# Meshmelt 0.1.13-rc.20 preview

Adds General smooth surfaces: source-driven analytic segmentation and existing MIT LSCM/bicubic B-spline patch fitting, rather than selecting only named whole-body families. Auto retains supported specific methods and uses general fitting otherwise. Closed periodic support topology and planar subdivision stability are corrected. For graph-like solids, a source-derived projection adapter fits an unstructured cap and constructs exact cap/ruled-wall/base boundaries. It rejects holes, undercuts and ambiguous overhangs rather than relaxing validity.

Frozen qualification: 11 new cases, 7 genuinely smooth downloadable variants across 4 geometric types, 5 within the 0.1 mm target and 2 sphere variants above target with warnings. Cone/rotation have 3 faces; sphere/remesh have 1; rotated tapered housing has 9; unstructured saddle/rotation have 6 (bicubic cap, four ruled B-spline walls and planar base). Four cases stay blocked: bent hollow pipe, warped ellipsoid, open negative, and the external NIST additive manufacturing artifact. No cases were substituted; no timeout occurred under the 90-second local supervisor budget.

The externally authored NIST artifact is not a successful conversion. Its partial recovery fails exact shared trim checks and is blocked. Generated source meshes are CC0; NIST source is US-government public-domain work with attribution S.P. Moylan et al./NIST. No STEP reference or generator lookup supplies conversion geometry. The frozen set was used during development and qualification, not as a blind independent generalization benchmark or training dataset.

The general path currently limits input to 30,000 triangles. It is not arbitrary scan/freeform recovery or original feature-history restoration. Independent spline charts may retain source patches or fail exact boundaries. No global G1 continuity claim is made across all patch joins; projected cap is one bicubic support with intentional wall/shoulder creases. Full source-fit and boundary-motion measurements remain reported.

Above-target fit alone remains a warned STEP download with accepted:false. Exact serialized geometry, solid, manifold, source integrity and other non-fit failures still block export. A faceted result is not relabeled as smooth success. Existing legacy analytic and strict mesh modes remain separate.

Actual workflow qualification used the existing public worker's fixed 20,000 area samples per direction, although the initial frozen plan stated 2,000; both RC19 baseline and RC20 used 20,000, with no sampling relaxation. These are sampled checks, not certified global error bounds. Original source bytes stay unchanged.

The Windows app performs conversion locally with bundled geometry libraries. No external Python, cloud account or AI provider is required. Private training code, datasets and checkpoints remain excluded. Third-party notices and corresponding-source materials are retained.

[RC23 release notes](docs/releases/0.1.13-rc.23.md).
