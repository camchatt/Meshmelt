# Mesh to CAD website handoff

A portable, static copy of the reviewed download website. No build step or package install is required. Serve this directory as the web root; preview with `python -m http.server 4317 --directory website` from the repository root.

Pages: `index.html`, `release-notes.html`, `privacy.html`. `app.js` loads local `release.json`; it does not call a cross-origin API. Links to downloads and the published sample intentionally use the existing hosted download service. The site performs no model conversion and has no CAD upload endpoint.

`release.json` describes the **currently hosted 0.1.5 Windows download**, verified against the live metadata on 2026-12-07. The repository application source is **0.1.10**. Do not advertise a newer downloadable ZIP until its artifact, checksum and notices have been prepared and published. Update the version, URL, size and SHA-256 together.

For Lovable, use the accompanying `docs/LOVABLE-HANDOFF.md`. Preserve the recorded model images and their accuracy caveat. The canonical URL still points to the existing public site; replace it only once the target domain is known. All assets use root-relative paths, so host at a domain root or adapt paths for a subdirectory.

This handoff excludes Sites identity, deployment credentials, upload tokens, platform-specific Worker code, private models and app binaries. The existing live website has not been modified. Original page source was reviewed from Sites commit f25caee325b9d1ce80db856d11512897a82ab978.

Font licences are included beside the font files. This directory does not change application or dependency licence terms.
