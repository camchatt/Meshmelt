# Lovable handoff — Mesh to CAD



Use this public repository: https://github.com/camchatt/mesh-to-cad



The standalone Windows application is at the repository root. The reviewed download website is in `/website`. The complete copy audit is `/docs/WEBSITE-COPY.md`. Keep the website and native application as separate runtimes: a web page cannot run the native geometry kernel or Windows executable in the browser.



## Brief to send to Lovable



Integrate the Mesh to CAD download website into my site, preserving the existing visual direction, recorded comparison images, accessible comparison slider, and reviewed copy in `/website`. Adapt the static HTML/CSS/JS to the site’s existing framework if needed. Add prominent links to the Mesh to CAD GitHub repository in navigation, near the download action, and in the footer. Keep project source, issue reporting and upstream engine credits distinct.



Clearly explain: import STL, OBJ and 3MF; reconstruct supported CAD surfaces; export accepted CAD as STEP; download cleaned meshes as STL. Do not advertise IGES, BREP or Rhino 3DM app export. Explain that the Windows app runs locally, preserves original uploads, needs no account or AI provider, and is free to use.



Retain the actual current download from `website/release.json`: version 0.1.10 at https://mesh-to-cad.camchatt.chatgpt.site/downloads/windows. The GitHub application source and downloadable Windows release are 0.1.10. Keep the file size, SHA-256 and download version together. Use direct absolute download links; the portable page uses a local metadata file so it does not depend on cross-origin API access or a Sites Worker.



Preserve the preliminary-software limits and sample caveats. The newer tested bolt workflow takes 2:23 on one machine and produces a Rhino-verified closed 563-face CAD solid, but its approximately 0.077 mm maximum sampled transition deviation still exceeds the separate 0.01 mm mesh-fidelity target. Do not turn that into a manufacturing or universal speed claim. Keep the recorded screenshots and pair them with the corrected 0.1.10 STEP example download.



Preserve privacy and release-note pages and the optional support link to https://buymeacoffee.com/camchatt. No advertising or analytics is required. Do not add model uploads, accounts, paid AI services or a pretend browser converter. Match the existing site’s routing and update the canonical URL once its real destination is known. Verify navigation, downloads, mobile layout, keyboard comparison control and checksum copying after integration.



## Included and excluded



Included: static pages, CSS, JS, local font files/licences, recorded example images, pinned public release metadata and source/issue links. Excluded: native binaries, private CAD models, Sites identity, deployment credentials, R2 bucket bindings and upload endpoints. The portable page links directly to GitHub release assets. The existing hosted Site download URLs remain aliases for the same files.



The ChatGPT-hosted download site publishes release 0.1.10. This handoff does not deploy or modify a Lovable project.
