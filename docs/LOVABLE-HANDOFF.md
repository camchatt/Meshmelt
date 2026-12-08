# Meshmelt — Lovable website handoff

Use the reviewed static website in `/website`. Convert it to the existing Lovable site's framework and host it there. Keep the visual direction, brand, fonts and keyboard-accessible mesh/solid comparison. This is a content/release update, not a redesign.

## Standing defaults

Read `architect.md`. Keep Cam's plain, direct voice. Focus on helping people modify meshes. Keep the short preview note; leave detailed fit figures in the measurement details and release notes. Do not promise every surface will be smooth or every CAD edit will work.

## Download comes first

`website/release.json` is the sole source of truth for the current Windows filename, version, byte count, SHA-256 and URL. `app.js` reads that static JSON; there is no `/api/release` dependency or Sites Worker to transplant.

The reviewed download files are supplied separately in `website/downloads/` with this handoff. Upload the exact ZIP, sample and STEP-result bytes to public asset storage. Keep the metadata's `/downloads/<filename>` paths working directly or redirect them to the same immutable objects. Do not put a ZIP in the JavaScript bundle, commit it to Git, or invent a GitHub release URL. The dependency-source archive is already included in the Windows ZIP; its optional separate link points to the existing verified public asset.

Before enabling the live download, stream the complete hosted file and compare its byte count and SHA-256 to release.json. Verify filename/content-disposition too. Until those assets are actually hosted, keep the download unavailable. Local handoff verification is not proof of a public deployment.

## Facts and timing

Input: STL, OBJ and 3MF. CAD output: accepted STEP. Mesh output: cleaned STL plus original file. No STEP/3DM input or IGES/BREP/3DM export. Windows x64, local conversion, no account or AI provider. Original files stay local. Inputs must be closed and non-self-intersecting; detected nonadjacent crossings are reported, not automatically repaired. Retained patches/facets and individual failed edits remain possible.

Conversion time is total wall time from first **Inspect mesh** through completion of **Prepare preview**, including import/cleanup, reconstruction, validation, topology and preview. The recordedRun object in release.json contains the measured build/sample and full elapsed seconds. Do not use engine-only quality.total_seconds, unit-test runtime, old historical tables or a universal speed claim. Preserve the bolt's confirmed-dimensions mode and its separate sampled fit note.

## Source and credits

Meshmelt source: https://github.com/camchatt/mesh-to-cad/tree/codex/mesh-preview-rc14 . Upstream engine credit: **mesh2cad by gregfranco**, https://github.com/gregfranco/mesh2cad . Keep those links distinct. Do not call source availability a new app-wide open-source licence grant.

Private training code, datasets, checkpoints, copied research fixtures and credentials are excluded. The optional current learning advice does not construct or accept geometry and is not needed by this public-safe download. Do not add model-training claims.

## Hosting checks

- Set absolute canonical and social-image URLs to the actual Lovable production domain. The portable source has no guessed new domain and must not retain the old Sites canonical.
- Check all three pages, mobile layout, comparison dragging and keyboard controls, checksum copying, download names, file sizes and checksums.
- Preserve local fonts/licences, privacy page, source/issues links and the optional real support link https://buymeacoffee.com/camchatt .
- Do not add accounts, CAD uploads, cloud conversion, paid AI, advertising, analytics, a database or secrets.
- Privacy must distinguish local model processing from ordinary hosting request logs. Recheck it if Lovable adds any scripts.

This handoff does not deploy a Lovable project or change the existing live website. The latest reviewed assets and measurements are recorded in release.json and the accompanying handoff verification.
