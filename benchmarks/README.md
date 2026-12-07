# Mechanical benchmark set

These historical controlled tests used Spatial Lab's authored STEP fixtures and analytic ground truth. That optional reference set is not included in the standalone application repository. They are not a general mesh or scan dataset. Each reference volume and bounding box is checked before STL generation. Source hashes and full results are in `results-0.1.2.json`. User geometry is not included. The fixture unit test generates its own known through-hole CAD locally and needs no external files.

| Part | Triangles | CAD faces | Smooth / Strict seconds | Result |
|---|---:|---:|---:|---|
| through-hole | 908 | 7 | 2.85 / 2.70 | Accepted in both |
| blind-hole | 904 | 8 | 3.06 / 2.68 | Accepted in both |
| stepped-shaft | 2012 | 5 | 3.03 / 2.90 | Accepted in both |
| four-hole-plate | 2796 | 10 | 9.39 / 9.38 | Accepted in both |
| filleted-block | 156 | 7 | 2.56 / 2.41 | Accepted in both |
| planar-bracket | 20 | 8 | 2.70 / 2.39 | Rejected in both |
| open-plate | 907 | 234 | 3.67 / 3.63 | Rejected in both |

The planar bracket is rejected by the existing requirement for recovered curved faces. This exposes a current product limitation; no acceptance rules were changed to pass the suite. The intentionally open plate correctly fails solid/manifold checks. Rejected face counts describe diagnostic candidates, not downloadable accepted solids.

Each policy ran once, with 20,000 distance samples and a 120-second process limit. Timings are machine-specific observations, not comparative performance claims. All fourteen inputs remained unchanged. CAD face counts and sampled distances alone do not prove suitability for manufacturing. External CAD interoperability was not run by this suite.

Run from the app directory with the converter Python environment:

```powershell
python -m scripts.mechanical_benchmarks --cad-fixtures C:/path/to/reference-step-fixtures --output data/benchmarks-new
```

The explicitly supplied fixture directory must contain the catalog's STEP files and `ground_truth_manifest.json`. Use a new output directory to preserve prior experiment history. Full STL/STEP/log outputs stay in ignored data storage.
