# 0.1.4 preliminary

STL, OBJ and 3MF geometry now enter an isolated local import and cleanup stage.
Existing Trimesh, lxml, libigl and NumPy/SciPy provide the capability without new
dependencies. Units, transforms, multipart instances and original hashes are
recorded. Textures, materials and slicer settings remain in the immutable upload
but are not carried into the working geometry.

Opening a model cancels and replaces the active project. Relaunching the EXE
resets the running workbench, or gracefully replaces an older release through
its authenticated localhost shutdown route. Data profiles have separate mutexes.
Old tabs follow the server's current project; stored browser job IDs do not
restore previous projects.

Cleanup records exact duplicate/degenerate removal, winding correction, bounded
small-hole patches and exclusion of small open sheets around retained closed
parts. Original and cleaned previews remain distinct. Unresolved cleanup blocks
CAD conversion. Separate parts and enclosed cavity boundaries remain separate;
cleanup is not a proof of self-intersection freedom or printer suitability.
See ../../MESH-IMPORT-REPAIR.md for exact limits.

Validation: 58 regression tests plus one additional unresolved-repair gate test,
five desktop request/relaunch tests, frontend build and ten website tests pass.
Frozen HTTP tests pass with Python/Node removed from PATH: both conversion modes,
malformed inputs, OBJ/3MF imports, original and cleaned downloads, primary bolt
sample and relaunch-to-empty-project behavior. Archive CRC and private-source
content audit pass. Dependencies, licenses and 0.1.1 source archive are unchanged.

The real handle cleanup took 7.69 seconds, retaining four closed parts and
removing two open sheets: 33,488 to 33,008 triangles; boundary edges 64 to zero,
nonmanifold vertices four to zero. The original hash is unchanged.

Final frozen bolt reconstruction passed in 130.14 seconds including preparation
and preview, retaining 563 CAD faces and the same 0.0444415965 mm forward and
0.0772453874 mm reverse sampled maxima. Literal 0.01 mm fidelity and raw STEP
parameter correspondence remain diagnostic failures, with warnings retained;
all mandatory confirmed-intent and native consistency checks pass.

Windows ZIP: 303,312,598 bytes, SHA-256
`19fd68dedf9ce916d2d3a015ff7af232f127b01f90d84076d89eb589137690b3`.
Publication identifiers and hosted hash verification are recorded separately.
