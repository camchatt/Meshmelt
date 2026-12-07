# MeshToCAD 0.1.1 preliminary redistribution corrections

The three concrete findings in the earlier audit are corrected in this release.
This review does not claim a complete transitive legal certification or a
bit-reproducible build of every upstream native dependency.

1. **Unverified sample removed.** `radar-body.stl` is absent from the final ZIP.
   It is replaced by an originally authored 40 × 30 × 6 mm plate with a 10 mm
   through-hole. The fixture has an MIT license, explicit provenance, immutable
   hash and included deterministic generator. Both conversion modes produce an
   accepted seven-face closed solid. Source files and the user's original
   downloads were not altered.
2. **Browser notice complete for the shipped bundle.** The exact
   `@react-three/fiber` v9.7.0 MIT notice is supplied. A private Vite sourcemap
   inventory identifies 12 browser packages contributing code; each has a
   distributed license file. The four previously questioned optional packages
   (maath, stats-gl, draco3d, MediaPipe) contribute no code to this bundle. Public
   source maps are not included.
3. **LibRaw source gap corrected.** The bundled 0.21.3 DLL's executable `.text`
   section matches conda-forge's `libraw-0.21.3-h0f5434b_0` byte for byte:
   `26025d08de7e21b05490de198ca497b424a5af775333796229c62ad40aa236dc`.
   Its own embedded recipe identifies the exact LibRaw and LibRaw-cmake archives;
   both supplied archives match those recipe SHA256 values. The source bundle
   includes the complete recipe/build configuration and LGPL-2.1 license, with
   source access stated in the notices. The release-date OCP build workflow and
   upstream OCCT patches are also supplied. No claim that a pristine OCCT archive
   alone reproduces the upstream wheel remains.

The cq_warehouse Apache-2.0 license, copyright and modification notice remain in
both the compiled application's resources and its visible license directory.
Dynamic native libraries remain separate and replaceable, with no additional
restriction on their third-party license rights.

## Final artifacts

`artifacts/releases/MeshToCAD-0.1.1-preliminary-portable-Windows-x64.zip`

- Bytes: **299376418**
- SHA256: `6e119fdec61dff45713c9d1105bcc699f66d9f8bc333042215b4098efe490541`

`artifacts/releases/MeshToCAD-0.1.1-preliminary-third-party-sources.zip`

- Bytes: **136317923**
- SHA256: `4834f58e3d4e8ca4f9b00e611450b921e23b1765f3aad8f5e2a566c58626a454`

The companion source ZIP is also embedded byte-identically in the binary ZIP.
All 11 upstream archive hashes and the final ZIP CRCs pass. The final viewport
asset `index-CjcU8c10.js` is present. Native and Windows file versions both report
`0.1.1-preliminary`.

## Validation

The rebuilt EXE was exercised with Python removed from its launcher environment
and PATH restricted to Windows directories. The final frozen smoke test passed
startup, assets, sample API, both conversion policies, BRep edge preview, immutable
source and downloaded STEP hashes, malformed input without a modal dialog,
single-instance behavior and clean shutdown. The content audit found no private
application implementation bytecode or debug/source maps in the binary bundle.

Evidence: `release-frozen-final.log`, `release-content-audit-final.json`,
`release-final-verification.json`, and `release-provenance/`. The separate
smooth-bolt numerical/export warnings remain documented; this licensing work
does not change its geometry or acceptance criteria.
