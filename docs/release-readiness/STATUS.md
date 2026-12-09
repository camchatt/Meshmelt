# Meshmelt 0.1.13-rc.19 preview

Adds smooth source-derived recovery of supported Z-axis stepped shafts, full tori, round bosses on rectangular stock, and drilled plates. These reconstruct as genuine cylinders, torus surfaces and planes instead of source-faceted fallback. The five recorded original meshes produce 7, 5, 1, 8 and 3 smooth CAD faces (plate, shaft, ring, boss mount, irregular dome).

Select Smooth mechanical primitives, or let Auto recognize a supported family. Optional bore diameter and torus major-radius controls regenerate CAD from the original mesh. Smooth dome reconstruction retains its real height control. These are bounded geometry families, not arbitrary scan/freeform or CAD-history recovery.

Valid CAD above the requested fit target can now be downloaded with a clear warning. Acceptance remains false when the fit target fails. The app displays measured mesh-to-CAD and CAD-to-mesh deviations and a Download STEP (above tolerance) button. A valid smooth candidate is not silently replaced by facets merely because its fit target fails. Solid, exact serialized STEP, topology, source integrity and other non-fit failures still block download. Intentional feature topology changes require an explicit matching design-topology check.

The original irregular dome measures about 0.31 mm sampled baseline deviation. At a 0.1 mm target it remains valid downloadable smooth CAD with a warning; a 0.4 mm target is an explicit looser fitting choice. Measurements are sampled rather than certified global bounds. Check dimensions and the edits you need before use.

The Windows app performs conversion locally. No external Python, cloud account or AI provider is required. Private learning/training modules, research datasets and checkpoints are excluded. Existing third-party licences, notices and dependency corresponding sources remain included.

Qualification results are supplied beside the release artifacts.
