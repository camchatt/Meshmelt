# Meshmelt 0.1.12 visual branding

Uses the approved original artwork retained in `brand/meshmelt-logo-source.png`. Lossless SVG viewport wrappers preserve exact artwork. Reversed logo is used on the workbench dark header and stopped screen; the mark supplies SVG/PNG favicons and a seven-resolution Windows ICO. `frontend/public/assets/brand` is copied by Vite and served through the existing local `/assets` mount. PyInstaller embeds `packaging/windows/assets/meshmelt.ico` into Meshmelt.exe. Portable releases retain the original artwork and asset usage notes.

No geometry or validation algorithms changed.
