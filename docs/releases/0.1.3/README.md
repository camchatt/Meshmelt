# 0.1.3 preliminary

The measured bolt demonstrates a general BRep distinction: neighboring trimmed
faces can share a compatible surface basis even when their profile contains
small creases. The release composes the three rising and seven falling helical
strips into one support per flank, preserving measured root and crest borders.
It then applies local OCCT knot operations to obtain genuine C1 continuity with
a declared 0.0000005 mm maximum support displacement. Common-basis control-hull
bounds on this specimen were below 0.000000004 mm. This is a bounded surface
approximation, not recovery of original CAD history or an assumed thread standard.

The existing head, recess, tip and measured transition are constructed first;
the final trimmed flank charts are composed afterward. Original 3D boundaries
and pcurve parameter ranges are retained. Every native edge/pcurve use must pass
the unchanged 0.000001 mm numerical consistency check. Unsupported composition
preserves the original valid CAD surfaces and records an explicit status/warning.

The specimen changed from 571 to 563 CAD faces, and Rhino 5 retained 563 faces in
one valid closed solid. Its long surfaces are one rising flank, one crest and
one falling flank. Independent comparison of the 542 protected upper-region faces, including the
191 head/recess faces, found zero numerical difference in the reported area,
centroid, bounding-box and edge-count properties. This is supporting evidence,
not a symbolic identity proof. The total face count is still dominated by the existing
measured transition and recess; those surfaces are deliberately preserved.

Source-run sampled maxima remain 0.04444 mm forward and 0.07725 mm reverse,
identical to the accepted baseline maxima. Sampled checks are not global bounds.
The source hash and confirmed 1.5 mm pitch, 16 mm head and 34.8 mm length remain
unchanged. Literal mesh-fidelity and raw exported exact-curve flags remain false
and their warnings are retained. Smooth intent remains distinct from a literal
0.01 mm match to STL facets or a manufacturing specification.

The C1 candidate took 129.20 seconds in the source run versus roughly 38.5 seconds
for the earlier representation. Its STEP grew from 9,112,042 to 9,629,677 bytes.
There is no GPU feature or general performance improvement claim. A tested
continuity partition accelerates the C0 research proxy, but its C1 extension
failed the strict parent-UV identity guard and was not adopted.

The primary app sample is now the owner-authorized Bolt_Test.stl, generated with
BoltGen in Rhino. Only the owner's three confirmed dimensions are preset; no
plugin implementation or standard thread designation is included. The authored
drilled plate remains available internally for both-mode release QA.

41 source tests and two localhost security tests pass. Frozen standalone HTTP checks, source/license inventory, UTF8 and the actual
bolt conversion pass. All eight frozen numerical report sections exactly match
the reviewed C1 source run. Final frozen conversion took 110.96 seconds, or
125.85 seconds including preparation and preview. Publication status is recorded
separately in the release manifest.
Third-party dependencies and their source materials are unchanged: the included
source companion retains its original 0.1.1 filename and SHA256.


The interactive preview retains a 0.025 mm requested linear deflection and uses
0.3 radian angular deflection, while numerical fidelity validation keeps its
original 0.001 mm / 0.06 radian settings. This display-only setting reduced the
measured C1 preview from 147.94 MB / about 53 seconds to 36.03 MB / about 11 seconds
in the source probe. True CAD boundary curves and original face labels remain
separate from display triangles. A known-cylinder regression checks that the
0.025 mm chord target survives this preview setting. Final frozen preview size,
face-ID/index mapping, and runtime are recorded in the release validation JSON.


Final portable archive integrity and member checks pass. The 300,292,712-byte
Windows ZIP SHA256 is
`c072369a82bd87918cd1e13eccc1a4dbe892b2669443c161a82975412979388b`.
The unchanged included source companion is 136,317,923 bytes, SHA256
`4834f58e3d4e8ca4f9b00e611450b921e23b1765f3aad8f5e2a566c58626a454`.
The final frozen interactive preview is 36,033,943 bytes, with 137,540 vertices
and 262,443 triangles; index and original CAD-face label checks pass. The sample
STL SHA and provenance, compiled support module, expected frontend asset and
absence of direct Python/debug artifacts were verified inside the final ZIP.
41 source tests, two localhost security tests, and five targeted preview/support
checks passed; the latter overlap existing tests rather than adding five to the
source count. No blanket CAD compatibility or manufacturing certification is claimed.

Published at https://mesh-to-cad.camchatt.chatgpt.site/ as Site version 15.
The full hosted Windows ZIP and original bolt STL were downloaded and checked
against the recorded size and SHA256. Temporary upload access was removed.
The owner confirmed the converted STEP works in Rhino with unified thread flanks.
The owner’s test of the downloaded application remains pending.

Site version 16 separates Original STL (input) from Converted STEP (CAD result),
provides the verified STEP directly, and states STL-only input with STEP output.
The Windows ZIP remains unchanged. The full hosted STEP SHA256 matches the
validated frozen-worker result.
