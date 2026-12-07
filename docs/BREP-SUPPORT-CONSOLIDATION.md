# BRep support consolidation experiment

This is the historical rejected **transition-loft** experiment. The later validated flank-chart operation is documented in [0.1.3](releases/0.1.3/README.md).

**Result: rejected as a refinement.** The experiment produced a mathematically
valid 232-face solid, but its sampled reverse deviation rose from 0.07725 to
0.91328 mm, its file grew fourfold, and its runtime grew to 477 seconds. It is
not a better conversion and is not offered as an accepted replacement. The
public 0.1.2 release and the default source path remain unchanged.

The accepted bolt is the motivating specimen, not the definition of the
operation. A BRep face is a trimmed part of a supporting surface. Many visible
edges can therefore mean different things: genuine geometric creases, trims of
one support, periodic seams, or unnecessary seams between independently built
supports. A wireframe alone cannot distinguish these cases.

## Native BRep evidence

The 0.1.2 specimen has 571 faces. Inspecting native geometry in its measured local
frame, before exact rational export, gives:

| Region | Supporting surface families | Faces |
|---|---|---:|
| Periodic shaft and tip | 11 helical ruled B-splines, 16 cylinders, cone, end plane | 29 |
| Measured transition below head | Piecewise ruled B-splines | 351 |
| Head and recess | 188 planes, 2 cones, 1 cylinder | 191 |

The periodic flanks already extend through many turns. They are not one face
per thread turn. The 351-face transition comes from a ruled loft between 28
wire sections: one lateral support for every compatible boundary interval and
every neighboring section pair. Exact same-domain unification cannot generally
merge these independently ruled supports into one identical mathematical
surface.

## Reused kernel operation

`SectionLoftPlan` distinguishes ruled and continuous native OCCT through-section
lofts. Continuous mode creates a support through the sections and therefore is
explicitly a **surface refit**, not an exact same-domain merge. Section geometry,
boundary correspondence, resulting support families and solid checks are logged.
Independent deviation validation remains mandatory.

Closed section curves have arbitrary parameter seams. The first boundary has
13 ordered edges, while later periodic section curves and the final circle each
initially have one. Letting OCCT guess compatibility produced unacceptable
candidate bounds, including a radial box bound of 55.07 mm for an intended
5 mm-radius transition. A lower polynomial degree did not resolve that mismatch.
Those trials were rejected, not promoted.

Classifying sampled UV points against the actual trimmed faces confirmed that
this was genuine geometric overshoot, not merely a loose support box: 5,908
classified samples included radius 56.58 mm. OCCT still reported a valid closed
solid. Mathematical BRep validity alone therefore cannot approve a reconstruction.

The next experiment explicitly matches **physical angular intervals**, derived
from the first exact boundary's ordered vertices and traversal direction.
Subsequent periodic curves are trimmed at these angles without refitting those
curves. Every section has the same ordered boundary intervals, and heuristic
compatibility adjustment is disabled. This requires star-shaped, monotone
single-circuit sections about the established local axis; unsupported geometry
is rejected rather than forced into that representation.

Direct source inspection found another necessary distinction: a smooth fit must
not treat a sampling artifact as geometric evidence. The last inferred transition
section, 0.002 mm below the head, had radius 5.8336–5.8518 mm because global axial
interpolation blended across the sharp shoulder into the 8 mm head. Intersecting
the immutable source triangles directly at that plane measures 4.9786–5.0000 mm.
`section_profiles.radial_profile_at_z` now measures each requested plane directly,
rejecting open or non-star-shaped boundaries. The record includes source hash,
plane/ray counts and measured final-section bounds. A parametric sharp-shoulder
test guards against that cross-feature interpolation error.

The tip intersection is scoped to the shaft it can modify. The upper components
must have a conservative native geometric bound entirely inside the unchanged
tip envelope before they can bypass that intersection. This avoids expensive
unnecessary intersections with the continuous support; it is not a relaxed
solid or distance criterion.

## Validation

Parametric tests use known frustum and cylinder geometry, including intentionally
different periodic parameter seams. They check native solid validity, analytic
volume, end bounds, face reduction and explicit operation classification. Actual
specimen promotion additionally requires the existing source, feature,
dimension, topology and native edge/pcurve checks, measured source and baseline
deviations, and independent preservation checks on the head/recess. Fewer faces
alone is not success.

## Measured specimen outcome

| Measurement | Accepted baseline | Experimental continuous loft |
|---|---:|---:|
| CAD faces | 571 | 232 |
| STEP bytes | 9,112,042 | 37,265,452 |
| B-spline control poles | 19,368 | 361,996 |
| Largest face, control poles | 420 | 55,328 |
| Sampled source → candidate maximum, mm | 0.04444 | 0.05178 |
| Sampled candidate → source maximum, mm | 0.07725 | 0.91328 |
| Transition source-vertex maximum, mm | 0.03127 | 0.05178 |
| Conversion time, seconds | 38.29 frozen / 38.52 source observation | 477.03 source observation |

The experimental loft has 12 lateral faces and two temporary end caps; the caps
are removed during assembly. The 29-face periodic shaft/tip and 191-face
head/recess account for the rest. The periodic flanks were already continuous
through multiple turns; the experiment did not simplify those flanks. Source
vertex deviations in the periodic and head/recess regions were preserved to
numerical precision. An independent head/recess comparison found 191 faces
with areas, centroids, bounds and edge counts matching within 8.96e-9 in the
reported numeric properties. This is supporting evidence, not an identity proof.

All 1,344 native face/edge uses passed the existing 1e-6 mm numerical consistency
bound (maximum 1.40023e-7 mm). The original source hash was unchanged; one valid
closed manifold solid, dimensions and periodic-feature checks passed. The
existing smooth-intent policy therefore reported `accepted: true`. That flag
does **not** establish that a refinement improved on its baseline: the large
reverse-deviation regression independently disqualifies this candidate. The
literal mesh-fidelity flag and raw exported exact-curve flag remain false, and
their warnings are retained. No criteria were relaxed to approve the experiment.

The existing OCCT approximate-surface probe failed its declared 1e-5 mm budget
(reported error 21.57 mm, `IsDone: false`) and was rejected. Exact restriction of
the B-spline supports to their face UV bounds removed no poles: those faces
already use their full support domains. The complexity comes from degree/knot
harmonization across the measured section curves, not unused support outside
the face. A general compact refit needs controlled boundary/section
approximation and comparison against the starting BRep, rather than blindly
merging faces or minimizing face count.

Four new geometry tests and the existing 30 tests pass. Reproduction is an
explicit development-only call to `reconstruct_intent(...,
refine_transition=True, merge_thread_flanks=False, smooth_thread_flanks=False)`. It selects direct source planes and the experimental
surface path; the default remains `False`, with the original construction body
and a regenerated plan matching the accepted baseline. Full raw geometry and
diagnostics stay in ignored `data/brep-consolidation-*`; sanitized numerical
results are in `BREP-SUPPORT-CONSOLIDATION.json`. No UI, release package or public
website was changed by this experiment.
