# Meshmelt website — Lovable handoff

Static source, images, fonts and local release.json. Lovable will convert and host this after review. Preserve the current layout and recorded comparison images; no redesign is required.

Run a local static server at this folder to preview it. app.js reads ./release.json, not /api/release. All Windows/sample/result/dependency-source links come from that metadata. Conversion takes place in the Windows app, not in the website.

The download assets are supplied separately in the reviewed handoff downloads folder. Lovable must host those exact bytes (or use equivalent public asset storage with a redirect) and preserve their filenames/checksums. Do not put a large ZIP in the JavaScript bundle or commit it to Git. Verify the actual download after deployment before declaring the new site live. Do not invent a GitHub release URL.

Timing is total elapsed from the first Inspect mesh stage through Prepare preview completion. Older kernel-only timing tables were removed. See architect.md and docs/LOVABLE-HANDOFF.md in the repository for standing requirements.

No account, CAD-upload endpoint, analytics, database, secret, Sites Worker or platform binding is needed. Existing application and third-party licences are unchanged.
