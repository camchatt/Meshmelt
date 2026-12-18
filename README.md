# Meshmelt — 0.1.13-rc.26 preview

<picture><source media="(prefers-color-scheme: dark)" srcset="brand/meshmelt-logo-reversed.png"><img src="brand/meshmelt-logo.png" width="480" alt="Meshmelt"></picture>

Turn supported meshes into usable CAD, locally on Windows. Open STL, OBJ or3MF, inspect and repair a working copy, then attempt CAD reconstruction and STEP export. The original upload stays available. Some details remain faceted; original sketches, feature trees and design history are not recovered.

[Website](https://labs.camchatt.com/) · [Windows preview and checksums](https://github.com/camchatt/Meshmelt/releases/tag/v0.1.13-rc.26) · [Report a problem](https://github.com/camchatt/Meshmelt/issues) · [Licensing](LICENSE.md)

## This preview

- Compact conversion controls, a full sample browser, preparation/repair phases, visible elapsed time and live worker status.
- Original and cleaned mesh triangle counts, actual CAD face counts, and source-named STEP downloads.
- Finished generated STEP candidates remain available with specific failed-check warnings and **Download STEP anyway**. This does not change a rejected candidate into a validated result. Failed, cancelled and incomplete workers cannot expose partial STEP files.
- Exact curve-on-surface validation blocks Strict Mesh Fidelity. Its diagnostic remains visible in other modes; ordinary solid, topology and geometry-integrity checks remain required for acceptance.
- Conversion has no automatic wall-time deadline; users can cancel. Internal numerical/search budgets remain bounded.
- Full source-mesh previews, accepted torus-boundary and topology corrections, compact mechanical routing and fitting-mesh reuse are retained. Default Smooth/Auto can try a separately validated, clearly labeled faceted fallback. The original smooth candidate/report are retained.
- Public builds exclude private learning checkpoints, training routines, research fixtures and customer models. Optional inference abstains without a local model; no model download or AI provider is required. No GPU dependency was added.

## Measurements and limits

The combined-code qualification completed321 geometry/lifecycle tests with no failures;8 opt-in tests were exercised separately. Real HTTP flows covered success, warnings, unsupported/open inputs, cancellation/retry, Plane Radar and sample downloads. Public sanitation was additionally checked with the rebuilt frozen executable.

One complex ring produced29,490 planar CAD faces. Sampled maximum deviations were0.00894mm mesh→CAD and0.00858mm CAD→mesh against the repaired source;0.0440mm and0.0361mm against the original upload. This is a faceted approximation, not a smooth reconstruction or a certified global distance bound.

**The observed run was slower.** Preparation took about268seconds and conversion704seconds, compared with previously reported153/383seconds. The new run overlapped regression work and ZIP compression, so the cause and a controlled performance comparison remain unresolved. Do not treat this preview as a speed improvement.

Canonical Vase recovery and Blume/Rhino editing qualification remain pending. Check dimensions, intended openings and practical CAD edits before relying on a result. A closed STEP alone does not establish a faithful, editable reconstruction.

Uploads are limited to50MiB and imports to2million triangles. CAD conversion admits up to500,000 working triangles. Direct Faceted STEP accepts up to50,000; admitted Smooth/Auto may use a checked30,000-triangle fitting copy while retaining full-source validation. These limits do not guarantee that a model can be converted.

## Source and build

This app-root source is an export of the reviewed combined integration. [Provenance and sanitation details](docs/releases/0.1.13-rc.26/PROVENANCE.json) identify the input commits and intentional public-build differences. The public version/profile is0.1.13-rc.26; private review archives were left intact.

Build the React frontend in `frontend/`, then use `packaging/windows/Meshmelt.spec` with the matching Python/CAD dependencies. Public builds deliberately omit private model weights and training code. Licenses and corresponding third-party sources accompany the Windows download. Private qualification inputs are not required by the application and are not distributed here.

The application source is available for inspection. No app-wide open-source license has been granted. Vendored mesh2cad retains its MIT license; separately licensed components and samples retain their own terms. See [LICENSE.md](LICENSE.md).

### Mac

The Windows portable download is not available for macOS, but the source app runs
on macOS with Python 3.12 and Node.js. From the repository root:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r packaging/windows/requirements-build.lock.txt
npm --prefix frontend ci
npm --prefix frontend run build
python -m converter_app.desktop
```