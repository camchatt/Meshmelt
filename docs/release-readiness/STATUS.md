# Meshmelt 0.1.13-rc.18 preview

Adds smooth irregular-dome recovery and real CAD height regeneration. Supported closed annular-grid domes reconstruct as a continuous B-spline cap, smooth skirt and planar bottom. Select Smooth analytic -> Smooth dome reconstruction; leave height blank for recovery or set an absolute height. The footprint and skirt remain fixed. Cap rise must remain within 0.5-2 times the source.

This is a bounded shape family, not arbitrary freeform or scan recovery. The included coarse irregular-dome example uses an explicit 0.4 mm sampled deviation target; baseline measured deviation is about 0.31 mm. A tighter 0.1 mm target rejects that example. Height-edited designs are measured against a source-derived adjusted mesh, with original-source baseline fitting separately required. No faceted fallback is silently substituted for a rejected smooth dome.

The same example produces three CAD faces at recovered, 24 mm and 30 mm heights. Check critical dimensions and the edits you need in your CAD program. Original sketches and feature history are not recovered. Other shapes may retain facets or fail.

The Windows app runs locally; the website supplies information and downloads. No cloud account or AI provider is required. Private training workflows, datasets and advisory learned checkpoints are excluded. Existing third-party licences, notices and dependency source materials remain included.

Qualification results are supplied beside the release artifacts.
