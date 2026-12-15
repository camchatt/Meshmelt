# Meshmelt0.1.13-rc.26 — Windows preview

This prerelease combines the reviewed interface, conversion-management and Smooth-workflow changes. Extract the entire Windows ZIP and open Meshmelt.exe. Keep `_internal` beside the executable. The version uses a separate data profile; older installed copies are not replaced.

Included: compact controls and full samples; preparation/repair phases and elapsed/live status; original/cleaned/CAD face counts; source-named STEP downloads; explicit warnings and Download STEP anyway; Strict-only exact-curve blocking; user cancellation without automatic job deadlines; full mesh previews; accepted torus/topology/compact-fit improvements and validated automatic faceted fallback.

The reviewed-code qualification had321 geometry/lifecycle tests with no failures, with8 opt-ins separately exercised. One ring reproduced the prior29,490-face faceted result with sampled maxima0.00894/0.00858mm against its repaired source. Sampled distances are not global bounds, and faceted CAD is labeled as such.

**Known limits:** observed preparation/conversion time increased to268/704seconds from prior153/383seconds. Concurrent regression work confounds the comparison; performance non-regression is unverified. Canonical Vase identity recovery and Blume/Rhino editing qualification remain pending. This is a preview, not a stable release or a speedup claim.

The public build differs from the private review only in public version/profile identity and removal of private checkpoint/training material. Inference abstains when no local model exists. Geometry code and reviewed frontend assets remain unchanged. No GPU dependency or model download was added. Customer models and private research fixtures are excluded.

[Website](https://labs.camchatt.com/) · [Source](https://github.com/camchatt/Meshmelt/tree/v0.1.13-rc.26) · [Licensing](https://github.com/camchatt/Meshmelt/blob/v0.1.13-rc.26/LICENSE.md)

The application source is inspectable; no app-wide open-source license has been granted. Upstream mesh2cad and other separately licensed components retain their licenses. Corresponding third-party sources remain the unchanged0.1.12 source companion and are supplied separately and inside the portable ZIP.
