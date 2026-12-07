# Meshmelt 0.1.11 rebrand

Source copied from the public camchatt/mesh-to-cad 0.1.10 standalone snapshot. The original Spatial Lab checkout is left intact.

Visible product names, executable metadata, Windows launcher filename and portable release folder now use Meshmelt. The browser title and bundled UI use Meshmelt. Geometry algorithms and third-party dependencies are unchanged.

The prebuilt 0.1.10 React frontend is reused with exact branding-only text substitutions matching the updated TypeScript source. Python launcher modules are rebuilt with PyInstaller from this source. No copied environment is required to run the frozen release.

Compatibility identifiers retained: Python packages `mesh2cad`, `converter_app` and `recovery`; `MESH_TO_CAD_*` environment variables; localhost session headers/globals; `%LOCALAPPDATA%/MeshToCAD`; existing repository/download URLs. Upstream mesh2cad attribution and historical release records remain intact.

Third-party source archives and license texts are retained from the verified immutable 0.1.10 package. Only the companion README and outer name change; upstream source hashes remain unchanged.
