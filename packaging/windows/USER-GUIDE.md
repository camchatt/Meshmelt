# Meshmelt 0.1.13-rc.25 preview

Extract the entire ZIP into a new folder and open Meshmelt.exe. Keep _internal beside it. RC25 uses its own local data folder. Older sessions stay open, so finish and export any work there before choosing Quit app. Opening RC25 again reconnects to the running project. Closing a browser tab leaves the service running.

<picture><source media="(prefers-color-scheme: dark)" srcset="brand/meshmelt-logo-reversed.png"><img src="brand/meshmelt-logo.png" width="480" alt="Meshmelt"></picture>

**Turn supported meshes into usable CAD, locally on Windows.** Meshmelt is a free,
open-source app for inspecting and cleaning mesh files, then attempting to recover
CAD surfaces for STEP export. It works best with clean, closed mechanical parts
with recognizable planes and curves.

This is preliminary software. Some details may stay faceted, smooth fitting may
change dimensions, and some models will not convert. Meshmelt does not restore the
original CAD sketches, feature tree or design history.

[Download for Windows](https://github.com/camchatt/Meshmelt/releases/tag/v0.1.13-rc.25) ·
[Previous 0.1.12 release and checksums](https://github.com/camchatt/Meshmelt/releases/tag/v0.1.12) ·
[Report a problem](https://github.com/camchatt/Meshmelt/issues) ·
[License](https://github.com/camchatt/Meshmelt/blob/main/LICENSE.md)

## What you can do

- **Open STL, OBJ or 3MF meshes** and inspect their dimensions, triangle count and
  geometry health in a 3D viewer.
- **Clean a copy of a mesh** with the available bounded repairs, then download a
  cleaned STL. Large openings and ambiguous nonmanifold regions may remain
  unresolved; cleanup does not guarantee CAD conversion or printability.
- **Attempt CAD reconstruction** using general surface fitting or supported smooth
  shell and mechanical-feature methods. Compare the source with the candidate and
  inspect its CAD faces, measurements and warnings.
- **Export accepted CAD as STEP**, for use in a STEP-capable CAD program. Rejected
  or incomplete candidates keep their diagnostics but are not offered as STEP
  downloads.
- **Download reports and logs** to understand what happened. Original uploads are
  preserved; model processing runs on your computer, with no account, cloud upload
  or AI provider required.

Meshmelt currently does **not** import STEP or Rhino 3DM, or export IGES, BREP or
3DM. OBJ materials/textures and 3MF slicer settings are not imported. STL and OBJ
coordinates are assumed to be millimetres; 3MF units and build transforms are
applied. See [import and cleanup details](https://github.com/camchatt/Meshmelt/blob/main/docs/MESH-IMPORT-REPAIR.md).

## Get the Windows app

1. Download the **Windows x64 portable ZIP** from the
   [website](https://github.com/camchatt/Meshmelt/releases/tag/v0.1.13-rc.25).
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
[small-part benchmark methodology](https://github.com/camchatt/Meshmelt/blob/main/benchmarks/README.md) and
[detailed capabilities, recorded results and limits](https://github.com/camchatt/Meshmelt/blob/main/docs/CAPABILITIES-AND-LIMITS.md).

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
[Read the technical details and accuracy caveats](https://github.com/camchatt/Meshmelt/blob/main/docs/CAPABILITIES-AND-LIMITS.md).

## Licensing and more information

Original application code is MIT-licensed. Bundled components retain their own licenses; see APPLICATION-SOURCE-LICENSE.md, THIRD-PARTY-NOTICES.txt and licenses/. Source and further documentation: https://github.com/camchatt/Meshmelt


## Smooth dome update (0.1.13-rc.18)

Supported annular-grid domes can now reconstruct as a continuous B-spline cap, smooth skirt and planar base, with height regenerated inside Meshmelt. Select Smooth dome reconstruction and set Dome height or leave it blank for source recovery. Footprint and skirt stay fixed; allowed cap rise is 0.5-2 times the source. The provided coarse example uses an explicit 0.4 mm sampled fit target and measures about 0.31 mm baseline deviation. Other freeform meshes and arbitrary sampling are not supported by this bounded method. See docs/releases/0.1.13-rc.18.md in the source distribution.


## Smooth dome update (0.1.13-rc.19)

Supported annular-grid domes can now reconstruct as a continuous B-spline cap, smooth skirt and planar base, with height regenerated inside Meshmelt. Select Smooth dome reconstruction and set Dome height or leave it blank for source recovery. Footprint and skirt stay fixed; allowed cap rise is 0.5-2 times the source. The provided coarse example uses an explicit 0.4 mm sampled fit target and measures about 0.31 mm baseline deviation. Other freeform meshes and arbitrary sampling are not supported by this bounded method. See docs/releases/0.1.13-rc.19.md in the source distribution.


# Meshmelt 0.1.13-rc.25 preview

Adds smooth source-derived recovery of supported Z-axis stepped shafts, full tori, round bosses on rectangular stock, and drilled plates. These reconstruct as genuine cylinders, torus surfaces and planes instead of source-faceted fallback. The five recorded original meshes produce 7, 5, 1, 8 and 3 smooth CAD faces (plate, shaft, ring, boss mount, irregular dome).

Select Smooth mechanical primitives, or let Auto recognize a supported family. Optional bore diameter and torus major-radius controls regenerate CAD from the original mesh. Smooth dome reconstruction retains its real height control. These are bounded geometry families, not arbitrary scan/freeform or CAD-history recovery.

Valid CAD above the requested fit target can now be downloaded with a clear warning. Acceptance remains false when the fit target fails. The app displays measured mesh-to-CAD and CAD-to-mesh deviations and a Download STEP (above tolerance) button. A valid smooth candidate is not silently replaced by facets merely because its fit target fails. Solid, exact serialized STEP, topology, source integrity and other non-fit failures still block download. Intentional feature topology changes require an explicit matching design-topology check.

The original irregular dome measures about 0.31 mm sampled baseline deviation. At a 0.1 mm target it remains valid downloadable smooth CAD with a warning; a 0.4 mm target is an explicit looser fitting choice. Measurements are sampled rather than certified global bounds. Check dimensions and the edits you need before use.

The Windows app performs conversion locally. No external Python, cloud account or AI provider is required. Private learning/training modules, research datasets and checkpoints are excluded. Existing third-party licences, notices and dependency corresponding sources remain included.


## Smooth dome update (0.1.13-rc.20)

Supported annular-grid domes can now reconstruct as a continuous B-spline cap, smooth skirt and planar base, with height regenerated inside Meshmelt. Select Smooth dome reconstruction and set Dome height or leave it blank for source recovery. Footprint and skirt stay fixed; allowed cap rise is 0.5-2 times the source. The provided coarse example uses an explicit 0.4 mm sampled fit target and measures about 0.31 mm baseline deviation. Other freeform meshes and arbitrary sampling are not supported by this bounded method. See docs/releases/0.1.13-rc.20.md in the source distribution.


# Meshmelt 0.1.13-rc.25 preview

Adds General smooth surfaces: source-driven analytic segmentation and existing MIT LSCM/bicubic B-spline patch fitting, rather than selecting only named whole-body families. Auto retains supported specific methods and uses general fitting otherwise. Closed periodic support topology and planar subdivision stability are corrected. For graph-like solids, a source-derived projection adapter fits an unstructured cap and constructs exact cap/ruled-wall/base boundaries. It rejects holes, undercuts and ambiguous overhangs rather than relaxing validity.

Frozen qualification: 11 new cases, 7 genuinely smooth downloadable variants across 4 geometric types, 5 within the 0.1 mm target and 2 sphere variants above target with warnings. Cone/rotation have 3 faces; sphere/remesh have 1; rotated tapered housing has 9; unstructured saddle/rotation have 6 (bicubic cap, four ruled B-spline walls and planar base). Four cases stay blocked: bent hollow pipe, warped ellipsoid, open negative, and the external NIST additive manufacturing artifact. No cases were substituted; no timeout occurred under the 90-second local supervisor budget.

The externally authored NIST artifact is not a successful conversion. Its partial recovery fails exact shared trim checks and is blocked. Generated source meshes are CC0; NIST source is US-government public-domain work with attribution S.P. Moylan et al./NIST. No STEP reference or generator lookup supplies conversion geometry. The frozen set was used during development and qualification, not as a blind independent generalization benchmark or training dataset.

The general path currently limits input to 30,000 triangles. It is not arbitrary scan/freeform recovery or original feature-history restoration. Independent spline charts may retain source patches or fail exact boundaries. No global G1 continuity claim is made across all patch joins; projected cap is one bicubic support with intentional wall/shoulder creases. Full source-fit and boundary-motion measurements remain reported.

Above-target fit alone remains a warned STEP download with accepted:false. Exact serialized geometry, solid, manifold, source integrity and other non-fit failures still block export. A faceted result is not relabeled as smooth success. Existing legacy analytic and strict mesh modes remain separate.

Actual workflow qualification used the existing public worker's fixed 20,000 area samples per direction, although the initial frozen plan stated 2,000; both RC19 baseline and RC20 used 20,000, with no sampling relaxation. These are sampled checks, not certified global error bounds. Original source bytes stay unchanged.

The Windows app performs conversion locally with bundled geometry libraries. No external Python, cloud account or AI provider is required. Private training code, datasets and checkpoints remain excluded. Third-party notices and corresponding-source materials are retained.
