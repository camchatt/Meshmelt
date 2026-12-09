# Meshmelt 0.1.13-rc.20 preview

Adds General smooth surfaces: source-driven analytic segmentation and existing MIT LSCM/bicubic B-spline patch fitting, rather than selecting only named whole-body families. Auto retains supported specific methods and uses general fitting otherwise. Closed periodic support topology and planar subdivision stability are corrected. For graph-like solids, a source-derived projection adapter fits an unstructured cap and constructs exact cap/ruled-wall/base boundaries. It rejects holes, undercuts and ambiguous overhangs rather than relaxing validity.

Frozen qualification: 11 new cases, 7 genuinely smooth downloadable variants across 4 geometric types, 5 within the 0.1 mm target and 2 sphere variants above target with warnings. Cone/rotation have 3 faces; sphere/remesh have 1; rotated tapered housing has 9; unstructured saddle/rotation have 6 (bicubic cap, four ruled B-spline walls and planar base). Four cases stay blocked: bent hollow pipe, warped ellipsoid, open negative, and the external NIST additive manufacturing artifact. No cases were substituted; no timeout occurred under the 90-second local supervisor budget.

The externally authored NIST artifact is not a successful conversion. Its partial recovery fails exact shared trim checks and is blocked. Generated source meshes are CC0; NIST source is US-government public-domain work with attribution S.P. Moylan et al./NIST. No STEP reference or generator lookup supplies conversion geometry. The frozen set was used during development and qualification, not as a blind independent generalization benchmark or training dataset.

The general path currently limits input to 30,000 triangles. It is not arbitrary scan/freeform recovery or original feature-history restoration. Independent spline charts may retain source patches or fail exact boundaries. No global G1 continuity claim is made across all patch joins; projected cap is one bicubic support with intentional wall/shoulder creases. Full source-fit and boundary-motion measurements remain reported.

Above-target fit alone remains a warned STEP download with accepted:false. Exact serialized geometry, solid, manifold, source integrity and other non-fit failures still block export. A faceted result is not relabeled as smooth success. Existing legacy analytic and strict mesh modes remain separate.

Actual workflow qualification used the existing public worker's fixed 20,000 area samples per direction, although the initial frozen plan stated 2,000; both RC19 baseline and RC20 used 20,000, with no sampling relaxation. These are sampled checks, not certified global error bounds. Original source bytes stay unchanged.

The Windows app performs conversion locally with bundled geometry libraries. No external Python, cloud account or AI provider is required. Private training code, datasets and checkpoints remain excluded. Third-party notices and corresponding-source materials are retained.

Qualification results are supplied beside the release artifacts.
