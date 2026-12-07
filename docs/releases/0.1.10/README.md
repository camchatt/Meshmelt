# Mesh to CAD 0.1.10 preliminary

This release packages the already verified `0.1.10-local-smooth-bolt` executable.
Its SHA-256 is `2274dbda39735db13cfc8bda8d88ad97641dcc734de749f638fdd9759e3b773d`.
The source and distribution checks do not require obfuscation, Cython-only
modules or suppression of public project attribution.

## Artifacts

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| MeshToCAD-0.1.10-preliminary-portable-Windows-x64.zip | 508374707 | `7901dc62c50f56a83e9ccaadcc5d22cecfa133c824cd6272b0ed8b20cdff0d76` |
| MeshToCAD-0.1.10-preliminary-third-party-sources.zip | 240847984 | `35d3c1722e60357f1a7674cf11425770ea9e1ef782b69d283a08466b2bb2bd4d` |

The portable ZIP includes the single expanded source companion. It does not
also include the superseded 0.1.1 source ZIP. Existing older release artifacts
were preserved. Manifest paths are relative filenames.

## Redistribution material review

The expanded companion preserves the eleven previously reviewed source/build
archives and adds seven: CasADi 3.8.2, CadQuery 2.6.1, NLopt 2.11.0, GCC 11.2.0,
MinGW-w64 9.0.0, the pinned MXE tree and its pinned dockcross build recipe.
The GCC and MinGW source checksums match those exact MXE recipes.

CasADi is LGPL-3.0-or-later. Its five shipped binding/core/compiler-runtime
binaries match the checksum-verified official wheel byte for byte. No solver
plugin DLLs are bundled. The GCC runtime exception does not remove the source
requirement for distributing the runtime libraries themselves; their matching
sources, patches/build recipes and license texts are supplied here. See the
[GNU explanation](https://www.gnu.org/licenses/gcc-exception-3.1-faq.html) and
[CasADi's source page](https://web.casadi.org/source/).

The existing native licenses are retained. Notices now correctly identify both
native VTK libraries and bundled Python VTK modules. Package-wide notices can
cover installed or optional components beyond imported modules. Dynamic
libraries remain separate and replaceable, with no added restriction on rights
granted by their licenses. This is an evidence-based inclusion review, not a
legal opinion. Application-wide source licensing remains separate.

## Verification

- [Content audit](content-audit.json): runtime completeness, approved sample
  hashes, credential-pattern checks, required notices and all eighteen source
  archive checksums pass. Public source/bytecode/native extensions are allowed.
- [Extracted startup smoke](startup-smoke.json): version, frozen status, localhost
  API and bundled UI pass in 6.87 seconds with Python environment variables
  removed and PATH restricted to Windows System32.
- [Wheel provenance](casadi-wheel-proof.json) and
  [dependency review](dependency-review.json) record the exact binary/source scope.
- Four packaging-audit regression tests pass. The identical EXE already passed
  the full bolt workflow and native Rhino verification; ZIP packaging did not
  repeat long geometry runs or claim new geometry measurements.

The smooth bolt remains a 563-face closed CAD result. Its approximately 0.077 mm
maximum sampled transition deviation still fails the separate 0.01 mm literal
mesh-fidelity target. Import normalization preserves raw OCCT diagnostics and
requires normalized exact validity; it does not relax that mesh target.

## Fresh source build

Build the frontend/native modules/EXE using the root README, then restore
materials from an explicit, checksum-pinned local 0.1.10 portable ZIP. The tool
copies no old executable over the fresh build and never uses the mutable
website download alias. A changed dependency lockfile blocks restoration until
a fresh review. Source companion generation is reproducible from
`packaging/windows/SOURCE-MANIFEST-0.1.10.json` and the provided preparation tool.
