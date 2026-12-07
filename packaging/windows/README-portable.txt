Meshmelt 0.1.12 preliminary - FREE portable Windows x64 application

0.1.12 adds the approved Meshmelt logo to the app, browser favicon, Windows icon
and portable release. The original logo sheet and customer assets are in brand/.

0.1.11 adopts the Meshmelt name throughout the app and portable distribution.
Geometry behavior and dependencies are unchanged from 0.1.10.

0.1.10 adds bounded smooth-shell and measured-joint reconstruction and fixes
smooth threaded-intent CAD parameter correspondence with an audited import
normalization. Raw OCCT import diagnostics remain distinct from normalized
exact validity. Reverse fidelity uses a disclosed per-face sample budget;
failed mesh-fidelity targets remain failed. The tested bolt result is one
Rhino-verified closed 563-face CAD solid; its sampled transition deviation
is about 0.077 mm, above the separate 0.01 mm mesh-fidelity target.

The executable is the tested build with internal version
0.1.12. It is packaged here as 0.1.12 preliminary.
Opening a model or relaunching starts a fresh project. No GPU compute is used.

1. Extract the ENTIRE ZIP with Windows "Extract All".
2. Open Meshmelt.exe. Keep _internal and licenses beside it.
3. Your default browser opens the workbench at a private localhost address.
   No Python, Node.js, CAD program, account, or AI provider installation is needed.
4. Try the included bolt sample (confirmed 1.5 mm pitch, 16 mm head, 34.8 mm length)
   or open an STL, OBJ or 3MF. Choose Smooth analytic or Strict
   mesh fidelity (0.01 mm), compare the original/candidate with edges, and download
   the STEP and evaluation report.
5. Use "Quit app" in the top-right corner to stop the local server. Closing the
   browser tab alone does not stop it; run Meshmelt.exe again to reopen it.

Windows 11 x64 is the tested platform. Use a current browser with WebGL support.
This is an unsigned preview; Windows may show an unknown-publisher warning.
The application is provided at no charge, with no license key or subscription.
No ads, telemetry, or remote geometry uploads are embedded in this application.

Your immutable uploaded sources, candidate jobs and logs are stored in:
  %LOCALAPPDATA%\MeshToCAD (retained for compatibility with existing projects)
They are not stored in the application directory. A second launch reopens the
same running app with a fresh project, cancelling its previous job. Importing a
new model also replaces the active project. Original files remain saved locally.
Only one geometry worker runs at a time. Interrupted jobs are
not treated as accepted conversions. The CLI accepts --no-browser, --port PORT,
and --data-dir PATH for local administration/testing.

RECOVERY LIMITS
This is experimental mesh-to-CAD reconstruction, not original feature-history
recovery. Inspect the downloaded measurements. Smooth analytic results may stand
slightly off the source's flat chords; Strict mode explicitly retains planar
source patches when needed. A STEP file existing does not mean every acceptance
gate passed. Common mesh defects are repaired on a copy with an explicit repair report.
Unresolved defects block CAD conversion; a validated cleaned STL is offered
when available. Cleanup does not certify self-intersection freedom or printability.
STL and OBJ units are assumed to be millimetres; 3MF units and build transforms
are applied. OBJ materials/textures and 3MF slicer settings are not imported. Display curves are sampled from true
BRep edges; display tessellation is not the exact CAD representation.

PRELIMINARY RELEASE LIMITS
This is experimental recovery software, not a general-purpose reverse-engineering
guarantee. Keep the original STL unchanged and inspect the report and resulting
solid in your CAD system. Dense input is allowed; 5,000 faces is not an input cap.
Smooth recovery may differ from STL facets, particularly after heavy decimation.
Known-dimension bolt recovery is a bounded single-start feature workflow requiring
explicit pitch, head diameter and overall length. Other profiles may be unsupported.
Reports distinguish confirmed dimensions, inferred features, sampled deviation and
numeric export warnings. A passing smooth-intent result does not establish a
manufacturing tolerance. Rejected outputs are not offered as STEP downloads.

THIRD-PARTY SOFTWARE / SOURCE ACCESS
Read THIRD-PARTY-NOTICES.txt, THIRD-PARTY-MANIFEST.json and licenses/.
Required third-party libraries, notices and licenses are included in this ZIP.
The third-party-sources folder includes
Meshmelt-0.1.10-preliminary-third-party-sources.zip with public native library
sources and build files. No separate download is required.
OCCT is LGPL 2.1 + exception; dynamic libraries remain separate and replaceable.
Libigl core is MPL 2.0; unused GPL/copyleft/restricted module binaries are not
included. No additional restriction is imposed on rights granted by those
third-party licenses. The library/application comes without warranty.

Application source and website handoff: https://github.com/camchatt/mesh-to-cad
CasADi/GCC/MinGW sources and build recipes are included in the expanded source
companion. Read the updated notices; previous source coverage is retained once.
