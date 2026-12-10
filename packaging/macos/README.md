# macOS build (arm64)

This directory adds an optional macOS build. The upstream project targets
Windows x64; these files were validated on macOS 27 / Apple Silicon with
Python 3.12 and Node 22.

## Prerequisites

- Python 3.12 (`brew install python@3.12` or equivalent)
- Node.js + npm
- Xcode Command Line Tools (`xcode-select --install`)

## Build

```bash
# From the repository root. Windows-only pins in the lockfile are pure-Python
# packages and install harmlessly on macOS.
python3.12 -m venv .venv
.venv/bin/python -m pip install -r packaging/windows/requirements-build.lock.txt
npm --prefix frontend ci
npm --prefix frontend run build

# Regenerate the .icns if needed (the committed file was built from
# brand/favicon-256.png):
#   sips -z 16 16 brand/favicon-256.png --out /tmp/icon.iconset/icon_16x16.png
#   ... (all 10 sizes) ...
#   iconutil -c icns /tmp/icon.iconset -o packaging/macos/assets/meshmelt.icns

.venv/bin/python -m PyInstaller --noconfirm packaging/macos/Meshmelt.spec
```

The result is `dist/Meshmelt.app`.

## Notes

- Native libraries (`OCP/.dylibs`, `vtkmodules/.dylibs`) are collected by
  PyInstaller's Mach-O analysis; unlike Windows, no manual `*.libs` copying is
  needed.
- Optional Cython extensions are expected to be `.so` on macOS. If none were
  compiled, the public Python modules are used and the app still works.
- `user_data()` in `converter_app/desktop.py` writes to
  `~/Library/Application Support/MeshToCAD` on macOS, leaving the Windows
  `%LOCALAPPDATA%` behavior unchanged.
- The app is not code-signed or notarized. Sign it before distributing:
  `codesign --deep --force --sign "Developer ID Application: ..." dist/Meshmelt.app`

## Verification performed

Built `.app` was launched and exercised end-to-end: local server started on
`127.0.0.1`, sample plate generated, `analytic` conversion completed in ~3.3s
via the frozen geometry worker, and a valid STEP file was exported.
