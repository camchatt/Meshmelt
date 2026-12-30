# Meshmelt

<picture><source media="(prefers-color-scheme: dark)" srcset="brand/meshmelt-logo-reversed.png"><img src="brand/meshmelt-logo.png" width="480" alt="Meshmelt"></picture>

Convert supported STL, OBJ and 3MF meshes to STEP for editing in CAD. Meshmelt is free and runs locally. Your original file stays on your computer. Some details can remain faceted. Check critical dimensions and try an edit before relying on the result.

## Downloads

| Platform | Public download | Setup |
| --- | --- | --- |
| Windows 10 or 11, 64-bit | [RC27.4 portable ZIP · 416.0 MiB](https://github.com/camchatt/Meshmelt/releases/download/v0.1.13-rc.27.4/Meshmelt-0.1.13-rc.27.4-portable-Windows-x64.zip) | Extract the whole folder and open `Meshmelt.exe`. [Setup and checksum](https://labs.camchatt.com/#windows-setup) |
| macOS | [RC26 source ZIP · 19.9 MiB](https://github.com/camchatt/Meshmelt/releases/download/v0.1.13-rc.26/Meshmelt-0.1.13-rc.26-source.zip) | Requires Python 3.12 and Terminal. [Setup commands and checksum](https://labs.camchatt.com/#mac-source-help) |

The Mac download is a source preview. Installation and conversion on macOS are still unverified. I’ll post the signed Mac app once Apple approves my developer enrollment and final checks pass.

This repository contains the **RC26 source**. The newer Windows RC27.4 preview is distributed as a binary. Use the download links above to get the intended files for your platform. STEP exports do not recreate sketches or feature history.

[Website](https://labs.camchatt.com/) · [Release notes](https://labs.camchatt.com/release-notes) · [Benchmarks](https://labs.camchatt.com/meshmelt/benchmarks) · [Report a problem](https://github.com/camchatt/Meshmelt/issues) · [Licensing](LICENSE.md)

## RC26 source preview

- Compact conversion controls, a full sample browser, preparation/repair phases, visible elapsed time and live worker status.
- Original and cleaned mesh triangle counts, actual CAD face counts, and source-named STEP downloads.
- Finished generated STEP candidates remain available with specific failed-check warnings and **Download STEP anyway**. This does not change a rejected candidate into a validated result. Failed, cancelled and incomplete workers cannot expose partial STEP files.
- Exact curve-on-surface validation blocks Strict Mesh Fidelity. Its diagnostic remains visible in other modes; ordinary solid, topology and geometry-integrity checks remain required for acceptance.
- Conversion has no automatic wall-time deadline; users can cancel. Internal numerical/search budgets remain bounded.
- Full source-mesh previews, accepted torus-boundary and topology corrections, compact mechanical routing and fitting-mesh reuse are retained. Default Smooth/Auto can try a separately validated, clearly labeled faceted fallback. The original smooth candidate/report are retained.
- Public builds exclude private learning checkpoints, training routines, research fixtures and customer models. Optional inference abstains without a local model; no model download or AI provider is required. No GPU dependency was added.

## RC26 measurements and limits

The combined-code qualification completed 321 geometry/lifecycle tests with no failures. Another 8 opt-in tests were exercised separately. Real HTTP flows covered success, warnings, unsupported/open inputs, cancellation/retry, Plane Radar and sample downloads. Public sanitation was additionally checked with the rebuilt frozen executable.

One complex ring produced 29,490 planar CAD faces. The largest sampled deviations were 0.00894 mm from mesh to CAD and 0.00858 mm from CAD to mesh against the repaired source. Against the original mesh they were 0.0440 mm and 0.0361 mm, respectively. This is a faceted approximation, not a smooth reconstruction or a certified global distance bound.

**The observed run was slower.** Preparation took about 268 seconds and conversion 704 seconds, compared with previously reported times of 153 and 383 seconds. The new run overlapped regression work and ZIP compression, so the cause and a controlled performance comparison remain unresolved. Do not treat this preview as a speed improvement.

Canonical Vase recovery and Blume/Rhino editing qualification remain pending. Check dimensions, intended openings and practical CAD edits before relying on a result. A closed STEP alone does not establish a faithful, editable reconstruction.

Uploads are limited to 50 MiB and imports to 2 million triangles. CAD conversion admits up to 500,000 working triangles. Direct Faceted STEP accepts up to 50,000. Smooth/Auto may use a checked 30,000-triangle fitting copy while retaining full-source validation. These limits do not guarantee that a model can be converted.

## Source and build

This app-root source is an export of the reviewed combined integration. [Provenance and sanitation details](docs/releases/0.1.13-rc.26/PROVENANCE.json) identify the input commits and intentional public-build differences. This source builds the 0.1.13-rc.26 preview.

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