"""Reuse audited redistribution materials without publishing private project history."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[2]
SOURCE_NAME = "MeshToCAD-0.1.0-preview-third-party-sources.zip"
BINARY_SHA256 = "b55c3374450fba415ba6478f0952f7d115ee14e222df2d1c39b3c695e1a4f9d7"
SOURCE_SHA256 = "e0748b09c6761e912b086e8ce5668464fec7e597a2728bee474fc7469eb0dae8"

NOTICES = """Mesh to CAD 0.1.0 preview - third-party notices

This package contains free/open-source components under their own licenses.
The licenses/ directory and THIRD-PARTY-MANIFEST.json preserve supplied notices.
Notices may include build dependencies or package-wide texts beyond the modules
actually used. The presence of a GPL license text in a source distribution does
not mean unused optional GPL binaries are included.

CAD kernel: Open CASCADE Technology 7.8.1, LGPL 2.1 plus OCCT exception.
Python bindings: OCP 7.8.1.1, Apache 2.0. Dynamic kernel libraries remain separate
and replaceable under _internal/cadquery_ocp.libs. No OCCT source was modified.

Geometry distance/parameterization: libigl core, MPL 2.0. Only pyigl_core.pyd is
included, not the optional GPL/copyleft/restricted modules. Source is unmodified.
Eigen 3.4.0 and nanobind 2.7.0 are included in the corresponding-source package.
FreeImage 3.18.0 uses its FreeImage Public License option; its source distribution
and bundled dependency license texts are supplied. FreeType 2.12.1 uses FTL.
VTK native support libraries use the VTK BSD license; Python VTK modules are not
included. NumPy/SciPy license files contain notices for their BLAS/runtime code.

Converter: gregfranco/mesh2cad, MIT, commit
3c504680364b7cde38c47695d22db71596660e99; original license included.
Python uses the PSF license. React/Three and other browser library notices are in
licenses/javascript. PyInstaller's bootloader exception permits application
redistribution; its supplied license texts are preserved.

Corresponding third-party source archive:
third-party-sources/MeshToCAD-0.1.0-preview-third-party-sources.zip
This archive is included in the Windows package. It contains original upstream
sources/build files, provenance URLs and SHA-256 hashes.
You may exercise the modification/relinking and other rights granted by the
included third-party licenses. This application imposes no additional restriction
on those rights. Library replacement/rebuilding may require matching ABI/export
names used by the original upstream wheel build.
"""

SOURCE_README = """Original unmodified upstream source archives for the native CAD/geometry
components distributed with Mesh to CAD 0.1.0 preview. Versions and hashes are
in SOURCE-MANIFEST.json. OCCT 7.8.1 + LGPL exception; OCP Apache2; libigl MPL2
core only; Eigen MPL2; nanobind BSD; FreeImage FIPL and bundled component terms;
FreeType FTL. Build recipes are included in upstream source archives.
Native libraries remain separate and replaceable in the binary download.
Distribute this archive alongside the application.
"""


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare(binary: Path, sources: Path, destination: Path, release: Path) -> dict:
    if digest(binary) != BINARY_SHA256 or digest(sources) != SOURCE_SHA256:
        raise ValueError("Input release archives differ from the audited baseline")
    if not (destination / "MeshToCAD.exe").is_file():
        raise FileNotFoundError("Build MeshToCAD.exe before preparing release notices")
    copied = {}
    with zipfile.ZipFile(binary) as original:
        for entry in original.infolist():
            relative = entry.filename.removeprefix("SpatialLab/")
            if entry.is_dir() or not relative.startswith("licenses/"):
                continue
            if ".." in Path(relative).parts:
                raise ValueError("Unsafe archive entry")
            payload = original.read(entry)
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
            copied[relative] = hashlib.sha256(payload).hexdigest()
        manifest = original.read("SpatialLab/THIRD-PARTY-MANIFEST.json")
    (destination / "THIRD-PARTY-MANIFEST.json").write_bytes(manifest)
    (destination / "THIRD-PARTY-NOTICES.txt").write_text(NOTICES, encoding="utf-8")
    release.mkdir(parents=True, exist_ok=True)
    output = release / SOURCE_NAME
    member_hashes = {}
    with zipfile.ZipFile(sources) as original, zipfile.ZipFile(
        output, "w", compression=zipfile.ZIP_STORED
    ) as rebuilt:
        for entry in original.infolist():
            if entry.filename == "README.txt":
                rebuilt.writestr("README.txt", SOURCE_README)
                continue
            payload = original.read(entry)
            rebuilt.writestr(entry, payload)
            member_hashes[entry.filename] = hashlib.sha256(payload).hexdigest()
    with zipfile.ZipFile(output) as rebuilt:
        for name, expected in member_hashes.items():
            if hashlib.sha256(rebuilt.read(name)).hexdigest() != expected:
                raise RuntimeError("Source archive member changed: " + name)
        records = json.loads(rebuilt.read("SOURCE-MANIFEST.json"))
        for record in records:
            if hashlib.sha256(rebuilt.read("sources/" + record["file"])).hexdigest() != record["sha256"]:
                raise RuntimeError("Source provenance mismatch: " + record["file"])
    # Keep this validation record private, outside the portable binary folder.
    result = {
        "preserved_license_files": len(copied),
        "license_sha256": copied,
        "source_members_preserved_sha256": member_hashes,
        "source_archive": output.name,
        "source_sha256": digest(output),
    }
    (release / "license-preservation-check.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("--baseline-binary", type=Path, required=True)
    parser.add_argument("--baseline-sources", type=Path, required=True)
    parser.add_argument("--dist", type=Path, default=ROOT / "dist/MeshToCAD")
    parser.add_argument("--release", type=Path, default=ROOT / "artifacts/releases")
    args = parser.parse_args()
    result = prepare(args.baseline_binary, args.baseline_sources, args.dist, args.release)
    print(json.dumps({k: v for k, v in result.items() if not isinstance(v, dict)}, indent=2))
