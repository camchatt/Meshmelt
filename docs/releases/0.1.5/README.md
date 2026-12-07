# 0.1.5 preliminary

Fixes the 0.1.4 3MF import rejection for multiple object IDs stored in one
referenced internal model file. The bounded resolver keys objects by model path
and object ID, preserves individual instances and transforms, and uses existing
Trimesh XML mesh/transform decoders. ZIP/XML/no-network guards remain enforced.
No dependencies or licenses changed.

Import and cleanup allow up to two million triangles under the existing upload
and expanded-package limits. CAD recovery retains a separate 500,000-triangle
limit, enforced in both API and UI. The warning appears when the original count
becomes available, before lengthy cleanup finishes. Dense files remain available
for inspection and cleanup downloads. This is not a promise that every smaller
mesh reconstructs successfully.

The sidebar shows original and cleaned triangle counts, separately from exact
CAD face counts. Each preparation/conversion job records its own start time;
the elapsed timer updates during processing and freezes at completion.

The supplied 3MF contains 964,158 triangles in two placed instances (962,718 and
1,440). Import and STL normalization took 6.75 seconds in the source proof.
Independent XML triangle counts and transformed vertex bounds agree. Slicer
modifier roles remain uninterpreted; all referenced geometry is retained.

64 source tests, five desktop tests, frontend build and ten site tests pass.
The shipping executable is checked with Python/Node absent from PATH, including
both recovery modes, normal imports, the actual supplied 3MF, immutable download,
preview, explicit dense-CAD rejection and relaunch reset. Raw customer geometry
remains outside Git and is not included in the application or website.

The final frozen test retained all 964,158 triangles and both closed components;
cleanup made no geometry changes. Preparation and preview took 222.40 seconds
(3:42 displayed). The warning and advancing timer were observed during the
running job. The handle UI separately showed 33,488 original / 33,008 cleaned
triangles and a completed 00:08 duration. These are individual test timings,
not performance guarantees.

Portable ZIP: 303,333,265 bytes; SHA-256
`b0b409ceb9e740a2a0acfc3c8b5a23753c00f9ed1f9b0b500a526b285f624825`.
Archive CRC and content audit pass; no private Python source/bytecode is bundled.
