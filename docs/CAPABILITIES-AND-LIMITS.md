# Capabilities, evidence and limits

This is the technical companion to the [user README](../README.md). It records
current restrictions and historical observations; it is not a universal
scan-to-CAD claim or a manufacturing certification.

## Limits and source counts

The [job service](../converter_app/services/mesh_jobs.py) enforces a 500,000-triangle
CAD conversion limit. Uploads are limited to 50 MiB, and import/cleanup to two
million triangles. These restrictions count source mesh triangles, not the faces
in reconstructed BRep CAD. No separate fixed output-face cap is declared; memory,
validation, preview generation and the receiving CAD application can still become
bottlenecks. There is no 5,000-triangle input requirement.

## Implemented methods

- General surface fitting groups source triangles into planes and curved surfaces
  where the geometry supports it.
- Smooth analytic defaults to Auto, which checks the geometry before choosing a
  supported method. Unsupported geometry uses general fitting; a failed
  specialized result is reported rather than relabelled as successful.
- Smooth shell reconstruction reuses Fourier/B-spline skin fitting and trimming
  for a supported pair of gently curved radial skins about the Y axis. The
  recorded CaseTop example has five smooth main skins but 22,119 CAD faces in the
  whole hybrid result. Tabs, lettering and uncertain details can remain faceted.
- Measured socket-joint reconstruction supports the checked 26 × 26 × 14.5 mm
  reference family. It records the parameter preset and checks it against the
  uploaded mesh, including every source vertex. It is not a general joint
  recognizer or recovered design history.
- Supported single-start bolt reconstruction requires confirmed pitch, head
  diameter and overall length. Compatible final thread flank supports can be
  consolidated, with bounded C1 profile-knot rounding. Unsupported composition
  retains the original valid CAD with an explicit report.

See [architecture](../architecture.md),
[thread recovery](../recovery/THREAD-RECOVERY.md),
[flank consolidation](BREP-SUPPORT-CONSOLIDATION.md) and the
[0.1.10 release record](releases/0.1.10/README.md).

## Accuracy and CAD validity are separate checks

General fitting and Strict mesh fidelity target 0.01 mm. Specialized smooth
reconstruction declares a separate surface-deviation target, defaulting to
0.1 mm; the measured joint method caps its target at 0.05 mm. Bidirectional sampled
deviation, source topology, solid validity, volume and applicable boundary checks
must pass before STEP export. These tests are not certified global error bounds.

The shell method also requires exact STEP curve-on-surface validity and uses
1e-6 mm sewing. Its recorded candidate was independently imported in Rhino 5.14 as
one valid closed solid with zero naked edges. Rhino's optional 2,000-face STEP
surface-joining limit must be disabled or raised for a large hybrid result.

Smooth threaded-intent jobs keep raw OCCT import diagnostics separate from
bounded parameter-curve normalization. Exact checking must pass on the normalized
imported CAD; surfaces, 3D curves and STEP bytes stay unchanged. This does not
change the separate literal mesh-fidelity result. Reverse validation uses a
100,000-point budget with coverage of every CAD face; all source vertices and
source triangle centres remain checked.

One documented bolt decreased from 571 to 563 CAD faces and was verified as a
closed solid in Rhino. Its maximum sampled transition deviation remains about
0.07705 mm, **failing the separate 0.01 mm literal mesh-fidelity target** even when
its smooth design-intent criteria pass. Fewer faces and a valid solid do not by
themselves prove accuracy or ease of editing. See the
[recorded bolt result](releases/0.1.10/README.md).

## Historical processing observations

| Example | Triangles | CAD faces | Seconds | Recorded scope |
|---|---:|---:|---:|---|
| Through-hole block | 908 | 7 | 2.85 | Historical 0.1.2 smooth conversion |
| Stepped shaft | 2,012 | 5 | 3.03 | Historical 0.1.2 smooth conversion |
| Four-hole plate | 2,796 | 10 | 9.39 | Historical 0.1.2 smooth conversion |
| Supported socket joint | 32,880 | 35 | 81.98 | Reconstruction and validation; no final preview or prior import/cleanup |
| Curved shell | 42,418 | 22,119 | 124.28 | Reconstruction and validation; about 141 s with final preview, excluding prior import/cleanup |

The [small-part benchmark](../benchmarks/README.md) used one run per policy,
20,000 distance samples and a 120-second process limit. The larger values are
historical development observations from different reconstruction paths and
checks, not fresh 0.1.12 benchmarks. They do not establish a seconds-per-face
formula, a speed ranking or guaranteed total processing times. The joint was
accepted under its then-current checks; the finalized shell run passed its exact
STEP check. These acceptance records are not manufacturing certification.

CPU geometry/index reuse, lighter previews and bounded validation sampling make
some complex results more practical. They do not remove the input limits.
[Acceleration results](ACCELERATION-RESULTS.md) distinguish measured CPU reuse from
conditional research. GPU conversion has not been implemented.

## Known practical gaps

Clean, closed mechanical meshes with recognizable surfaces are the best starting
point. Noisy scans, organic shapes, missing geometry and unsupported features can
fail. Above 500,000 triangles, reduce a copy externally before conversion; heavy
decimation can erase useful surface information. Entirely planar parts currently
fail the recovered-curve acceptance gate. A cleaned STL can be downloaded without
passing the stricter CAD gates. Original sketches and feature history are not
recovered. Inspect topology, measurements, deviations and critical fit before
using exported CAD.


## 0.1.13 preview source update

Adds source-crossing reports, portable trim reconstruction, and parallel geometry checks. Some surfaces retain facets and individual edits can fail. Non-self-intersecting input is required; detected nonadjacent crossings block conversion. Optional learning adapters and private reference geometry are excluded from this source checkout. No new binary release is published by this commit.


## Smooth dome update (0.1.13-rc.18)

Supported annular-grid domes can now reconstruct as a continuous B-spline cap, smooth skirt and planar base, with height regenerated inside Meshmelt. Select Smooth dome reconstruction and set Dome height or leave it blank for source recovery. Footprint and skirt stay fixed; allowed cap rise is 0.5-2 times the source. The provided coarse example uses an explicit 0.4 mm sampled fit target and measures about 0.31 mm baseline deviation. Other freeform meshes and arbitrary sampling are not supported by this bounded method. See docs/releases/0.1.13-rc.18.md in the source distribution.


## Smooth dome update (0.1.13-rc.19)

Supported annular-grid domes can now reconstruct as a continuous B-spline cap, smooth skirt and planar base, with height regenerated inside Meshmelt. Select Smooth dome reconstruction and set Dome height or leave it blank for source recovery. Footprint and skirt stay fixed; allowed cap rise is 0.5-2 times the source. The provided coarse example uses an explicit 0.4 mm sampled fit target and measures about 0.31 mm baseline deviation. Other freeform meshes and arbitrary sampling are not supported by this bounded method. See docs/releases/0.1.13-rc.19.md in the source distribution.


# Meshmelt 0.1.13-rc.20 preview

Adds smooth source-derived recovery of supported Z-axis stepped shafts, full tori, round bosses on rectangular stock, and drilled plates. These reconstruct as genuine cylinders, torus surfaces and planes instead of source-faceted fallback. The five recorded original meshes produce 7, 5, 1, 8 and 3 smooth CAD faces (plate, shaft, ring, boss mount, irregular dome).

Select Smooth mechanical primitives, or let Auto recognize a supported family. Optional bore diameter and torus major-radius controls regenerate CAD from the original mesh. Smooth dome reconstruction retains its real height control. These are bounded geometry families, not arbitrary scan/freeform or CAD-history recovery.

Valid CAD above the requested fit target can now be downloaded with a clear warning. Acceptance remains false when the fit target fails. The app displays measured mesh-to-CAD and CAD-to-mesh deviations and a Download STEP (above tolerance) button. A valid smooth candidate is not silently replaced by facets merely because its fit target fails. Solid, exact serialized STEP, topology, source integrity and other non-fit failures still block download. Intentional feature topology changes require an explicit matching design-topology check.

The original irregular dome measures about 0.31 mm sampled baseline deviation. At a 0.1 mm target it remains valid downloadable smooth CAD with a warning; a 0.4 mm target is an explicit looser fitting choice. Measurements are sampled rather than certified global bounds. Check dimensions and the edits you need before use.

The Windows app performs conversion locally. No external Python, cloud account or AI provider is required. Private learning/training modules, research datasets and checkpoints are excluded. Existing third-party licences, notices and dependency corresponding sources remain included.


## Smooth dome update (0.1.13-rc.20)

Supported annular-grid domes can now reconstruct as a continuous B-spline cap, smooth skirt and planar base, with height regenerated inside Meshmelt. Select Smooth dome reconstruction and set Dome height or leave it blank for source recovery. Footprint and skirt stay fixed; allowed cap rise is 0.5-2 times the source. The provided coarse example uses an explicit 0.4 mm sampled fit target and measures about 0.31 mm baseline deviation. Other freeform meshes and arbitrary sampling are not supported by this bounded method. See docs/releases/0.1.13-rc.20.md in the source distribution.


# Meshmelt 0.1.13-rc.20 preview

Adds General smooth surfaces: source-driven analytic segmentation and existing MIT LSCM/bicubic B-spline patch fitting, rather than selecting only named whole-body families. Auto retains supported specific methods and uses general fitting otherwise. Closed periodic support topology and planar subdivision stability are corrected. For graph-like solids, a source-derived projection adapter fits an unstructured cap and constructs exact cap/ruled-wall/base boundaries. It rejects holes, undercuts and ambiguous overhangs rather than relaxing validity.

Frozen qualification: 11 new cases, 7 genuinely smooth downloadable variants across 4 geometric types, 5 within the 0.1 mm target and 2 sphere variants above target with warnings. Cone/rotation have 3 faces; sphere/remesh have 1; rotated tapered housing has 9; unstructured saddle/rotation have 6 (bicubic cap, four ruled B-spline walls and planar base). Four cases stay blocked: bent hollow pipe, warped ellipsoid, open negative, and the external NIST additive manufacturing artifact. No cases were substituted; no timeout occurred under the 90-second local supervisor budget.

The externally authored NIST artifact is not a successful conversion. Its partial recovery fails exact shared trim checks and is blocked. Generated source meshes are CC0; NIST source is US-government public-domain work with attribution S.P. Moylan et al./NIST. No STEP reference or generator lookup supplies conversion geometry. The frozen set was used during development and qualification, not as a blind independent generalization benchmark or training dataset.

The general path currently limits input to 30,000 triangles. It is not arbitrary scan/freeform recovery or original feature-history restoration. Independent spline charts may retain source patches or fail exact boundaries. No global G1 continuity claim is made across all patch joins; projected cap is one bicubic support with intentional wall/shoulder creases. Full source-fit and boundary-motion measurements remain reported.

Above-target fit alone remains a warned STEP download with accepted:false. Exact serialized geometry, solid, manifold, source integrity and other non-fit failures still block export. A faceted result is not relabeled as smooth success. Existing legacy analytic and strict mesh modes remain separate.

Actual workflow qualification used the existing public worker's fixed 20,000 area samples per direction, although the initial frozen plan stated 2,000; both RC19 baseline and RC20 used 20,000, with no sampling relaxation. These are sampled checks, not certified global error bounds. Original source bytes stay unchanged.

The Windows app performs conversion locally with bundled geometry libraries. No external Python, cloud account or AI provider is required. Private training code, datasets and checkpoints remain excluded. Third-party notices and corresponding-source materials are retained.
