# Meshmelt - 0.1.12 preliminary

<picture><source media="(prefers-color-scheme: dark)" srcset="brand/meshmelt-logo-reversed.png"><img src="brand/meshmelt-logo.png" width="480" alt="Meshmelt"></picture>

Version 0.1.12 applies the approved orange mesh-to-solid logo to the workbench, favicon, Windows executable icon and portable package. The original artwork is retained in `brand/`.

Meshmelt is the new project name. Version 0.1.11 changes branding, the Windows executable, and portable package names; reconstruction behavior and dependency versions are unchanged from 0.1.10. Existing local projects remain under `%LOCALAPPDATA%\MeshToCAD` for compatibility. Repository and website URLs retain their existing addresses.

[Application source](https://github.com/camchatt/mesh-to-cad) ·
[Website handoff](docs/LOVABLE-HANDOFF.md) ·
[Reviewed website copy](docs/WEBSITE-COPY.md) ·
[Source licensing status](LICENSE.md)

The standalone Windows application is at this repository's root. The portable
download website and its assets are in [website/](website/). Current public
Windows download: **0.1.12 preliminary** from the
[GitHub release](https://github.com/camchatt/mesh-to-cad/releases/tag/v0.1.12). Snapshot provenance and
publication exclusions are recorded in [SOURCE-SYNC.md](docs/SOURCE-SYNC.md).

Independent, local Windows mesh cleanup and mesh-to-STEP converter. This
standalone repository contains reviewed application source, published samples,
tests, license materials and release records. Its research methods originated in
Spatial Lab; that research application is not included here.

Published releases and installation guidance: https://mesh-to-cad.camchatt.chatgpt.site/
Release 0.1.12 is available from that download site and the public [GitHub release](https://github.com/camchatt/mesh-to-cad/releases/tag/v0.1.12).

## Original reconstruction methods

Smooth analytic now defaults to **Auto**, which checks the uploaded geometry
before choosing a supported reconstruction method. It builds fresh CAD and
validates the serialized STEP; it does not look up a previous result by filename
or hash. Original uploads remain immutable.

- **Smooth shell reconstruction** reuses the original Fourier/B-spline skin
  fitting and trimming method. It currently supports a pair of gently curved
  radial skins about the Y axis. CaseTop's main shell becomes five smooth
  surfaces. Exact curved boundary triangles connect these skins to tabs,
  lettering and uncertain feature facets. Candidate boundary vertices move by
  measured amounts; original mesh data stays intact. This is a hybrid CAD result,
  with smooth main skins and partly faceted details.
- **Threaded socket joint reconstruction** reuses the original measured feature
  recipe. It currently supports the checked 26 × 26 × 14.5 mm reference family.
  The measured parameter preset is recorded, then checked against the uploaded
  mesh, including every source vertex. It is not advertised as inferred design
  history or a general joint recognizer.
- Other geometry uses the existing general surface-fitting method. A failed
  specialized reconstruction is reported; it is not replaced by an all-faceted
  solid and labeled successful.

The supported reconstruction methods declare a separate surface-deviation
target (default 0.1 mm; the joint method additionally caps its target at 0.05 mm).
Measured bidirectional deviations, source topology, solid validity, volume and
the original method's boundary-distance checks must pass before STEP export.
The shell method also requires exact STEP curve-on-surface validity and uses
strict 1e-6 mm sewing. Its CaseTop candidate was independently opened/imported in
Rhino 5.14 as one valid closed solid with zero naked edges. For this large hybrid,
disable Rhino's optional 2,000-face surface-join limit when importing STEP.
These sampled measurements are not certified global deviation bounds. General
fitting and Strict mesh fidelity retain their existing 0.01 mm target.

## Constraints

Smooth threaded-intent jobs record raw OCCT import diagnostics separately from
bounded parameter-curve normalization. Exact checking must pass on the normalized
imported CAD; surfaces, 3D curves and STEP bytes stay unchanged. This does not
change the 0.01 mm mesh-fidelity result. Reverse validation uses a disclosed
100,000-point budget with coverage of every CAD face, while all source vertices
and source triangle centers remain checked.

STL, OBJ and 3MF geometry can be imported and cleaned locally before CAD
conversion. Original uploads stay intact; cleanup operations, units and measured
topology are reported. Downloading a closed cleaned mesh is separate from passing
the stricter STEP gates. Large openings and ambiguous nonmanifold regions may
remain unresolved. See [import and cleanup](docs/MESH-IMPORT-REPAIR.md).

Best for clean, closed mechanical meshes with recognizable surfaces. Smooth
recovery can change dimensions; strict fidelity can create many CAD faces.
Neither mode restores original CAD history. Thread recovery is experimental,
bounded to supported single-start bolt features and requires confirmed pitch,
head diameter and overall length. Preserve mesh detail: 5,000 triangles is not
an input requirement. Sampled deviations are not certified global bounds.

Original files stay immutable. Rejected/incomplete candidates have reports and
logs but no STEP export. Exact STEP parameter-correspondence warnings remain
visible even when the separately declared smooth-feature criteria pass. See
[architecture.md](architecture.md) and [thread recovery](recovery/THREAD-RECOVERY.md).

## Source setup

Use Windows x64, Python 3.12 and Node.js. From this directory:

```powershell
git clone https://github.com/camchatt/mesh-to-cad.git
cd mesh-to-cad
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
Invoke-WebRequest "https://github.com/camchatt/mesh-to-cad/releases/download/v0.1.10/MeshToCAD-0.1.10-preliminary-portable-Windows-x64.zip" -OutFile "data/release-materials/MeshToCAD-0.1.10-preliminary-portable-Windows-x64.zip"
# Optional: compile native extensions (Python modules also work).
# python packaging/windows/compile_native.py
python -m PyInstaller --noconfirm packaging/windows/Meshmelt.spec
python packaging/windows/restore_release_materials.py --archive data/release-materials/MeshToCAD-0.1.10-preliminary-portable-Windows-x64.zip
python packaging/windows/verify_release.py --folder dist/Meshmelt --profile data/frozen-verified --expected-version 0.1.10 --startup-only
python packaging/windows/audit_release.py dist/Meshmelt --output data/content-audit.json
python packaging/windows/package_release.py --folder dist/Meshmelt --sources dist/Meshmelt/third-party-sources/MeshToCAD-0.1.10-preliminary-third-party-sources.zip --version 0.1.10-rebuilt
```

Obtain the exact 0.1.10 portable ZIP from the immutable release asset:
[MeshToCAD-0.1.10-preliminary-portable-Windows-x64.zip](https://github.com/camchatt/mesh-to-cad/releases/download/v0.1.10/MeshToCAD-0.1.10-preliminary-portable-Windows-x64.zip).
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
A local rebuild is labelled `0.1.10-rebuilt` above to distinguish it from the
published artifact; native builds are not claimed to be bit-reproducible.

See the [0.1.1 review](docs/releases/0.1.1/REVIEW.md) for identified redistribution
corrections and validation limits. Third-party source archives remain outside
Git and are included in the portable distribution. The portable website source is included in `website/` with its reviewed handoff
in `docs/LOVABLE-HANDOFF.md`; it is independent of the native app runtime.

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
