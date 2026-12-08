# Meshmelt architecture

This standalone converter is separate from Spatial Lab's STEP inspection app.
The browser worker now exposes the original Spatial Lab reconstruction methods
as explicit bounded strategies, rather than substituting a faceted conversion.

## Reconstruction strategies

`auto` screens the actual uploaded mesh and chooses `mechanical_joint`,
`radial_shell`, or the existing `generic` analytic detector. Selection uses
geometry, never filenames, source hashes or prebuilt result files. Every
candidate is freshly constructed in a new job folder. Explicit strategies
reject unsupported families, and downstream failures remain visible.

`mechanical_joint` reuses the measured ball-joint/Wand feature recipe from
`scripts/reconstruct_wand.py` in the original research worktree. Its dimensions
are a reference preset, not a claim of inferred dimensions. Bounds and volume
screen the family; the actual STEP must pass all-source-vertex exact boundary
distance, bidirectional sampled fidelity, source topology and volume checks.
The reference method retains its stricter maximum 0.05 mm distance target.

`radial_shell` reuses the original CaseTop radial Fourier/B-spline skin method.
It supports paired large gently curved skins about the Y axis, with the radial
origin at X=Z=0. It fits and trims smooth skins. Candidate boundary vertices
move to the calculated skin curves; retained triangles incident to curved skin
edges become exact three-curve B-spline triangles. Other feature triangles keep
straight edges. This replaces the former loose fuzzy join with a strict 1e-6 mm
sew and avoids overlapping transition ribbons. Source arrays remain immutable;
excessive boundary motion, flipped feature triangles, invalid surfaces and sampled
local Jacobian sign reversals are rejected. Applicability, main skin faces,
transition faces, candidate vertex motion and replaced triangle counts are reported. It rejects
results without substantial smooth skin coverage; it does not claim an
all-smooth or parametric recovery of detail.

Typed `strategy_options` expose maximum sampled deviation (default 0.1 mm),
fit-selection distance (0.03 mm). The legacy sewing-tolerance field remains
accepted for API compatibility; the exact boundary method always uses 1e-6 mm
and reports that actual value. These are
explicit specialized-method criteria, separate from the generic 0.01 mm target.
Strict mesh policy and confirmed thread intent retain their existing generic
or intent-specific pipelines. CadQuery is reused for the original deterministic
feature construction; preview remains the app's OCP display path, without VTK.

Specialized acceptance records `criteria_policy=smooth_reconstruction` and
requires every declared validity, manifold, fidelity, source-integrity,
reference-distance and volume check. Radial-shell acceptance additionally requires
the serialized STEP's exact curve-on-surface check. A smaller face count alone never grants
export. Tiny retained triangular planar faces omitted by OCCT tessellation use
their exact three straight boundary edges/vertices; curved trims are rejected.
For a STEP-healed collapsed planar boundary, only two straight edges in one
wire with a finite CAD bounding-box diameter below one quarter of the proxy
deflection may use a boundary proxy. Its diameter is disclosed and added to
both directional fidelity maxima before acceptance. Large or curved omitted
faces still fail. The default STEP reader is retained. Shell closure is measured
with BRepCheck_Shell, rather than relying on an unset cached TopoDS closed flag.
The CaseTop exact-band result was independently opened and imported by native
Rhino 5.14 as one valid closed solid with zero naked edges at ordinary 0.01 mm
document tolerance. Rhino's optional 2,000-face join limit must be disabled for
this 22,119-face hybrid; this verification does not establish every exporter's
interoperability. Its main reconstructed skins are smooth; feature details remain
partly faceted, so it is not an all-smooth detail reconstruction.
It runs locally on Windows. The original uploaded mesh is immutable; every
conversion gets a separate job directory and candidate.

## Runtime

- `frontend/` presents original/candidate geometry and measured outcomes.
- `converter_app/mesh_routes.py` validates requests and serves job artifacts.
- `converter_app/services/mesh_jobs.py` supervises an isolated geometry worker.
- `recovery/browser_worker.py` prepares previews and invokes conversion.
- `recovery/mesh_import.py` normalizes bounded STL/OBJ/3MF scene geometry while
  preserving the immutable uploaded blob, unit authority and instance transforms.
  Production 3MF references are scoped by model part and object ID; Trimesh
  decodes each mesh while a bounded object graph composes its placements.
  Import/cleanup permits 2 million triangles; CAD recovery remains capped at
  500,000. See [import boundaries](docs/mesh-import-repair.md).
- `recovery/mesh_repair.py` creates and validates an auditable cleaned-mesh
  candidate. This is independent of CAD reconstruction and its acceptance gates.
- `mesh2cad/` is the vendored MIT surface detector and BRep builder.
- `recovery/validation.py` and `recovery/topology_audit.py` measure geometric
  validity, sampled bidirectional fidelity, topology and source integrity.
- Open CASCADE/OCP executes CAD operations. Display meshes are secondary to the
  resulting BRep; a valid solid alone does not establish a useful reconstruction.

The supervisor records stage messages, heartbeats, errors and native exit codes
in one downloadable log. The deadline is configurable; it is not a performance
or quality guarantee. Failed/rejected results are not offered as STEP exports.

Import preparation retains `original.<ext>`, normalized `imported.stl`, cleanup
candidate `repaired.stl` and both ledgers. Only a topologically validated cleanup
becomes `source.stl`; original and working previews remain distinct. CAD reports
declare the effective deviation reference. Generic CAD topology compares source
boundary components, total genus and expected material solids, including nested
void orientation, instead of assuming every model is one body. Cleanup-ready
does not certify geometric self-intersections or manufacturing suitability. See
[the workflow and tested limits](docs/MESH-IMPORT-REPAIR.md).

## Thread reconstruction work

The generic cylinder/cone/sphere/torus detector does not by itself recover a
thread as one repeating helical feature. A separate, bounded recognizer and
kernel executor are being developed. Recognition must produce inspectable
measurements and an explicit hypothesis; it must not infer a standard thread
designation from approximate diameter alone.

Any reconstructed thread must record axis, pitch/lead, handedness, radial
profile, axial extent, fit evidence and uncertainty. A typed deterministic plan
must be validated before kernel execution. Parametric fixtures supply known
answers independently of the recognition process.

STL vertices, flat facets, inferred smooth surfaces and user dimensions are
distinct evidence. Recovering an intended smooth surface can conflict with a
strict distance bound to coarse mesh chords. Reports must retain both results;
neither the tolerance nor the evaluation metric may change silently.

An optional typed `intent` request records user-confirmed thread pitch, head
diameter and overall length. Supplying it explicitly requests smooth feature
recovery using those constraints. The original source-fidelity workflow remains
the default when intent is omitted. A smooth-intent result must identify its
criteria policy; a failed literal mesh-distance target remains reported as
failed even when confirmed design constraints and kernel checks pass.

Native thread construction is checked against independent parametric material
occupancy and analytic volume expectations. Helical-face volume calculations
require checked integration: the default and adaptive mass routines can disagree
materially on these surfaces. Gauss–Kronrod integration is compared with a fine
display-mesh volume; numerical mass alone is insufficient evidence that a Boolean
operation retained the core.

STEP topology diagnostics include exact curve-on-surface validation in addition
to ordinary kernel validity and shared-edge incidence. External CAD import is a
separate interoperability check: apparent kernel closure alone does not establish
Rhino closure.

Smooth-intent acceptance requires an adaptive curve/pcurve consistency check of
every native edge use before export, with a declared 0.000001 mm numerical bound.
Rational NURBS conversion supplies the Rhino-compatible STEP representation.
The smooth-intent exporter stores corrected pcurves projected by GeomProjLib.
OCCT 7.8 import can replace those high-degree pcurves with a coarse cubic
approximation. A scoped smooth-intent import policy therefore regenerates only
failing face-edge parameter curves, without changing any surface or 3D curve.
It verifies identical underlying geometry handles and immutable STEP bytes,
audits every nondegenerate edge use adaptively, and requires exact BRepCheck on
the normalized imported shape. Measured numerical edge annotations may not
exceed 0.000001 mm. Raw-import exact validity remains a separate diagnostic;
it is never relabeled as a raw pass. This is CAD import normalization, not a
manufacturing tolerance or a source-fidelity relaxation. Generic and radial
strategies keep their existing readers.

Smooth-intent fidelity evaluates at most 100,000 reverse exact-surface sites:
per-face stratified proxy vertices and centroids plus 20,000 seeded area samples.
Every CAD face receives vertex and centroid coverage. All source vertices,
source triangle centroids and seeded forward samples remain checked. Reports
disclose the full available count, selected count, policy and phase timings.
This sampled policy does not certify a global maximum. The Bolt_Test comparison
retained a failed 0.01 mm fidelity result (about 0.077 mm reverse deviation), while
the old-candidate validation stage fell from about 9.5 minutes to 78.8 seconds.
Imported normalized geometry is reused for feature checks, topology and preview
inside the same job; it is not a cached reconstruction result.

## Export and diagnostics

Preparation audits an already closed, manifold, correctly oriented mesh once
before skipping redundant no-op repair passes. The original bytes and the
actual serialized working mesh are still independently checked. Repair rules
and conversion policies are unchanged.

Generic conversion shares the actual reimported STEP shape within its worker
between fidelity validation, topology audit and preview. It never substitutes
the pre-export shape for a serialized roundtrip. No native shape survives the
job, and no shape is reused for a different source or candidate.

The smooth-intent worker can reuse one job's immutable fine proxy and libigl
AABB between validation and independent feature checks. Its key includes the
STEP content hash and proxy deflection. Native OCP state is not cached across jobs: STEP
reimport, material, dimension and topology checks remain independent. There is
no global cache or GPU compute backend. See `docs/ACCELERATION-RESULTS.md` for
the measured benefit and the single-pair benchmark limitation.

The application offers STEP only for a completed, accepted result. Reports and
logs remain available for unsuccessful experiments. Output face count, file size,
surface types and deviations must be visible before download. The removed
faceted-solid shortcut is not a supported conversion mode.

Private diagnostic reports and source/build tooling are not public releases.
Third-party licenses and corresponding-source obligations remain applicable to
any packaged application; the earlier license audit is not superseded here.

## Experimental BRep support consolidation

The development-only `refine_transition=True` path tests continuous section
supports, explicit periodic boundary correspondence and direct source-plane
measurements. It is absent from the UI and is not part of the default workflow.
The measured 232-face candidate was rejected
as a refinement: reverse deviation, spline complexity, file size and runtime
regressed despite passing the existing smooth-intent checks. Its reports mark
promotion as requiring an independent baseline comparison; intent acceptance is
not refinement approval. See [the experiment record](docs/BREP-SUPPORT-CONSOLIDATION.md).


## Final trimmed flank charts

The default known-dimension reconstruction composes compatible final helical
flank supports after all existing material-changing booleans. Shared U bases and
boundary control rows establish the exact C0 composition. Explicit pcurve V
translations retain the existing trims. Local OCCT degree/knot operations then
produce genuinely C1 profile supports with a typed maximum displacement budget
of 5e-7 mm; a common polynomial basis supplies a global control-hull displacement
bound. No thread standard is assumed. All native edge/pcurve, dimension,
source-deviation and topology checks remain mandatory. Unsupported composition
retains the original valid CAD surfaces and reports why it was not applied.

Numerical validation can temporarily partition degree-one C0 charts while
retaining authoritative CAD face IDs and UV evaluation. This does not change
exported topology or interactive display geometry. The C1 proxy partition probe
was rejected by its strict identity guard; ordinary C1 validation remains in use.
See the [0.1.3 evidence](docs/releases/0.1.3/README.md) for the actual specimen,
Rhino import and runtime/size tradeoffs.


Preview meshing uses the same 0.025 mm requested linear deflection with a separate
0.3 radian angular setting. Fidelity validation retains 0.001 mm / 0.06 radian
settings. Exact edge overlays and parent CAD face IDs remain authoritative for
selection; preview density does not alter exported geometry or acceptance.


## Website handoff policy

Website updates follow `architect.md`: Lovable converts and hosts after review; keep download metadata current, copy plain and practical, and timings measured from Inspect mesh through Prepare preview completion. Private training assets are excluded.
