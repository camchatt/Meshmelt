# Local mesh import and cleanup

This workflow accepts STL, OBJ and 3MF geometry. It produces a mesh cleanup
candidate before any CAD conversion. A cleaned mesh is not a recovered BRep and
does not inherit STEP acceptance merely because its triangle topology is closed.

## Source and working artifacts

The supervisor saves the uploaded bytes as `original.<ext>`. An isolated worker
then creates:

- `imported.stl`: geometry normalized for the existing conversion boundary.
- `import-report.json`: original/normalized hashes, format, units, instances,
  transforms and STL float32 quantization where applied.
- `repaired.stl` and `repair-report.json`: a derived candidate and its ledger.
- `source.stl`: the effective conversion input, copied from `repaired.stl` only
  when its actual serialized file passed cleanup checks; otherwise `imported.stl`.
- `source.display.json`: the original normalized geometry for comparison.
- `working.display.json`: the cleaned working geometry when it differs.
- `source-info.json`: effective health plus original health, both hashes and
  explicit cleanup/import metadata.

Original STL bytes are retained exactly when no cleanup is required, including
the confirmed bolt fixture. The original upload is never overwritten. Candidate
jobs copy the original and the ledgers. CAD reports identify whether measured
deviation refers to the normalized original or the cleaned working mesh.

## Formats and units

Trimesh supplies the existing local geometry loaders and scene transforms. OBJ
and 3MF mesh instances are expanded with their placement transforms; separate
closed parts are retained rather than implicitly fused. 3MF model units are
converted to millimetres, including transformed translations. STL and OBJ do
not supply authoritative unit metadata. Choose their source units before
uploading or use the default mm assumption. The worker normalizes the selected
units to mm before repair or conversion, records the scale and its source, and
keeps the original file unchanged. STL inputs already in mm keep their bytes
at the normalization step. Workbench dimensions and CAD tolerances use mm.
Colors, textures and slicer settings are not carried into the geometry-only
working STL; the complete original upload remains downloadable.

3MF packages are checked before eager decompression or scene expansion: at most
512 entries, 200 MiB expanded total, 100 MiB per entry, bounded compression ratios,
2,000,000 stored/expanded triangles, at most 1,000 expanded mesh instances, and an
acyclic component graph. Unsafe package paths, XML document types/entities and
external resource references are rejected. OBJ material loading is disabled and
no resolver fetches local or remote material files. Standard in-package 3MF
components and Production extension references are resolved by `(model part,
object ID)`. Multiple mesh objects in the same referenced file, root build-item
references, nested local component assemblies, reflected placements and differing
model units are supported. Child model build sections are ignored as required by
the Production extension; cross-file references inside non-root components are
rejected. Component graphs are limited to 64 levels. Only referenced objects are
instantiated, with object type, source file, ID and transform recorded in the
import ledger. All referenced mesh types, including `other`, are retained;
slicer support/modifier/negative-volume roles are **not** interpreted or booleaned.
Unsupported packaging receives an explicit error rather than silently omitting
geometry. CAD recovery has a separate 500,000-triangle computational limit; larger
meshes can still be imported for inspection and cleanup.

The resolver reuses Trimesh's mesh and transform decoders because its generic
3MF scene loader cannot distinguish several object IDs referenced from the same
external model part. Graph scoping and placement follow the
[3MF Production Extension](https://github.com/3MFConsortium/spec_production/blob/master/3MF%20Production%20Extension.md).
Parametric regression tests cover this arrangement, scoped IDs, nested/reflected
transforms, unit conversion, ignored child builds and hostile graph/package cases.

A reported Bambu-style project was reproduced locally without changing its
upload: 14,771,286 bytes, SHA-256
`032be0a1a783efcf8117f242d6282b691d1a65bfd56349be8d59933ef7a57be9`.
Its two referenced meshes contain 962,718 and 1,440 triangles, respectively;
normalization preserves both placements and all 964,158 triangles. The derived
STL is 48,207,984 bytes. Import plus STL serialization took 6.75 seconds in one
local run, with about 1.90 GB peak process working set from the XML tree and
geometry arrays. This is import evidence, not proof of repair or CAD suitability.
The ignored `data/3mf-import-fix-001/` folder holds the source copy and proof.

## Cleanup operations

The typed `MeshRepairPlan` bounds deterministic cleanup to:

1. Exact coordinate indexing, exact duplicate removal and exactly zero-area or
   collapsed triangle removal. No tolerance-based global welding is performed.
2. Consistent triangle winding. Closed-shell containment parity uses the already
   installed libigl winding-number query so an intentional enclosed cavity keeps
   its inward boundary orientation instead of being filled conceptually.
3. Planar three/four-edge boundary loops no wider than 5% of the model diagonal.
   Every added patch is identified in the report. Larger or branched openings
   remain unresolved rather than receiving a guessed surface.
4. Separate small open components only when closed parts already exist and the
   excluded components contribute at most 5% of total surface area. All closed
   components remain. The report does not assert the removed sheets' design role.

No operation assumes that an arbitrary nonmanifold junction can be repaired
without changing intended geometry. Point-touching closed parts, large open
boundaries and unresolved junctions stay explicit. Through-holes in an already
closed solid remain intact. Parts are not joined by default. The actual exported
STL is reimported and checked; an in-memory success is insufficient.

The report status is `ready`, `partial` or `unresolved`, with `changed`, a short
message, before/after counts, component counts and an operation ledger. `ready`
means the output meets the declared closed/manifold/winding/degeneracy checks.
It does **not** certify geometric self-intersections, wall thickness, clearance,
material suitability or printability on every printer. Source and unresolved
diagnostic artifacts remain available.

## CAD acceptance and multiple bodies

Generic CAD validation accepts multiple closed solids when their boundary-shell,
Euler/genus and expected material-solid counts agree with the source. It no
longer rejects a valid compound solely because `solids != 1`. Negative nested
source shells count as cavity boundaries, not extra positive solids. A candidate
that turns an enclosed void into a separate positive solid is rejected. The
existing manifold, sampled fidelity and CAD reconstruction gates remain; cleanup
does not relax them or promise arbitrary freeform surface recovery.

## Reuse and dependency decision

The implementation uses already installed Trimesh, NumPy/SciPy, lxml and libigl;
no new paid service, network processing or dependency is required. [Manifold's
upstream documentation](https://github.com/elalish/manifold) describes a local,
Apache-licensed robust solid Boolean library, but it is not a general open-mesh
hole repair system and was not added merely to make unsupported repair claims.
[MeshFix's upstream licensing](https://github.com/pyvista/pymeshfix) is GPL/commercial
dual licensing; it was not incorporated into this private binary distribution
without a separate licensing decision.

## Evidence

Parametric tests cover 3MF inch units and nested component transforms, OBJ
material-fetch prevention, malicious ZIP/XML/graph cases, exact source retention,
duplicate/degenerate/winding cleanup, a small missing triangle, a large opening
left untouched, through-hole and nested-cavity preservation, separate parts,
nonmanifold point contacts, serialized output and worker preparation. A known
two-solid CAD compound passes source topology checks; a wrongly positive inner
solid in a cavity does not.

The supplied ErgoKiwi STL completed full import/cleanup/previews in a measured
7.69 seconds. Its original 33,488 triangles comprised four closed parts and two
small open sheets. The cleanup retained the four closed parts and 33,008
triangles, removed only the two sheets (480 triangles; 0.186% of surface area),
and reimported with zero boundary edges or nonmanifold links. The original hash
was unchanged. No hole filling, welding, part fusion or CAD reconstruction was
used for that cleanup. Private geometry and raw evidence remain in ignored data
storage; the source is not a general repair benchmark.
