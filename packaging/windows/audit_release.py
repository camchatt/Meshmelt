"""Read-only content/protection gate for a built portable converter folder."""
from __future__ import annotations

import argparse
import hashlib
import json
import marshal
from pathlib import Path
import types
import zipfile

from PyInstaller.archive.readers import CArchiveReader

FORBIDDEN = (
    "spatial lab", "spatiallab", "spatial_lab", "spatial-lab", "camchatt",
    "research.mesh_cad", "cadinspector", "#/inspect",
)
OWNED_PACKAGES = ("converter_app", "recovery")
EMPTY_PACKAGES = {"converter_app", "converter_app.services", "recovery"}
NATIVE_MODULES = {
    "converter_app.atomic_json", "converter_app.config", "converter_app.desktop",
    "converter_app.mesh_routes", "converter_app.services.mesh_jobs",
    "recovery.mesh_import", "recovery.mesh_repair",
    "recovery.browser_worker", "recovery.convert", "recovery.occ_tools",
    "recovery.surface_proxy", "recovery.topology_audit", "recovery.validation", "recovery.support_join",
}


def string_hits(value: str) -> list[str]:
    return [term for term in FORBIDDEN if term in value.lower()]


def code_strings(code):
    if not isinstance(code, types.CodeType):
        return
    yield code.co_filename
    yield from code.co_names
    for constant in code.co_consts:
        if isinstance(constant, str):
            yield constant
        elif isinstance(constant, types.CodeType):
            yield from code_strings(constant)


def audit(folder: Path) -> dict:
    failures = []
    total = 0
    files = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(folder).as_posix()
        payload = path.read_bytes()
        total += len(payload)
        files.append(relative)
        if string_hits(relative):
            failures.append({"file": relative, "reason": "private project filename"})
        if path.suffix.lower() in {".py", ".pyc", ".pyx", ".c", ".cpp", ".map", ".pdb"}:
            failures.append({"file": relative, "reason": "source/debug artifact"})
        lowered = payload.lower()
        for term in FORBIDDEN:
            if term.encode() in lowered or term.encode("utf-16le") in lowered:
                failures.append({"file": relative, "reason": "private project content", "term": term})
    exe = folder / "MeshToCAD.exe"
    archive = CArchiveReader(str(exe))
    pure = archive.open_embedded_archive("PYZ.pyz")
    owned_bytecode = []
    for name in pure.toc:
        if name.startswith(OWNED_PACKAGES) and name not in EMPTY_PACKAGES:
            owned_bytecode.append(name)
        if name.startswith(("spatial_lab", "research")):
            failures.append({"module": name, "reason": "private project module"})
        code = pure.extract(name)
        for value in code_strings(code):
            if string_hits(value):
                failures.append({"module": name, "reason": "private project bytecode metadata"})
                break
    if owned_bytecode:
        failures.append({"reason": "custom implementation in Python bytecode", "modules": owned_bytecode})
    launcher = marshal.loads(archive.extract("desktop_entry"))
    if any(string_hits(value) for value in code_strings(launcher)):
        failures.append({"reason": "private launcher metadata"})
    native = []
    for module in sorted(NATIVE_MODULES):
        parent, name = module.rsplit(".", 1)
        matches = list((folder / "_internal" / Path(*parent.split("."))).glob(name + ".*.pyd"))
        if len(matches) != 1:
            failures.append({"reason": "missing/ambiguous compiled module", "module": module})
        else:
            native.append(module)
    for required in ("README.txt", "THIRD-PARTY-MANIFEST.json", "THIRD-PARTY-NOTICES.txt", "licenses/MESH2CAD-MIT.txt"):
        if not (folder / required).is_file():
            failures.append({"reason": "missing redistribution material", "file": required})
    source_archive = folder / "third-party-sources/MeshToCAD-0.1.1-preliminary-third-party-sources.zip"
    source_count = 0
    try:
        with zipfile.ZipFile(source_archive) as sources:
            if sources.testzip() is not None:
                raise ValueError("Source archive CRC mismatch")
            for item in json.loads(sources.read("SOURCE-MANIFEST.json")):
                if hashlib.sha256(sources.read("sources/" + item["file"])).hexdigest() != item["sha256"]:
                    raise ValueError("Upstream source checksum mismatch")
                source_count += 1
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        failures.append({"reason": "required bundled third-party sources invalid", "detail": str(exc)})
    return {
        "passed": not failures, "files": len(files), "unpacked_bytes": total,
        "executable_sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
        "compiled_custom_modules": native, "custom_implementation_bytecode": owned_bytecode,
        "bundled_upstream_archives_verified": source_count,
        "failures": failures,
        "limit": "Content gate and native compilation raise inspection effort; they do not guarantee secrecy.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.folder)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["passed"] else 1)
