# Website copy review — 2026-12-07



Reviewed the live Site source at commit `f25caee325b9d1ce80db856d11512897a82ab978`: home page, install/release notes, privacy page, download states, checksum control, comparison accessibility text, support text and footer links. The revised complete copy is implemented in `website/` rather than being left as suggestions.



## Confirmed capabilities



| Category | Supported in the app |

| --- | --- |

| Mesh input | STL, OBJ, 3MF |

| CAD export | STEP, for accepted candidates |

| Mesh output | Cleaned STL and preserved original upload |

| Other output | Evaluation JSON, construction record, import/repair reports, log |

| Not an app feature | STEP/3DM input; IGES, BREP or 3DM export |



Rhino `.3dm` files made during independent verification are not a general app export capability. Do not advertise them as one. The CAD source remains a BRep; display triangles are a viewport representation.



## Changes made



- Replaced the narrow mesh-to-STEP headline with mesh-to-CAD language; explicitly named input, CAD output and cleaned-mesh output.

- Added the actual application GitHub repository in navigation, the primary action area and footer. Kept the upstream engine link separately labelled.

- Distinguished application source from the dependency source archive and avoided calling public source availability an open-source licence grant.

- Explained local conversion, no account/AI-provider requirement, and the difference between the local app and a hosted download page.

- Kept preliminary-software, sampled-deviation, thread-scope, preserved-original and failed-conversion limits in plain language.

- Distinguished the hosted 0.1.5 download from the newer 0.1.10 repository source. The existing download URLs/checksum were verified; no nonexistent 0.1.10 download is advertised.

- Preserved historical sample screenshots and download metrics. Added newer test evidence separately: 2:23 total, 87-second validation, 563 smooth faces, closed Rhino solid, and the remaining approximately 0.077 mm transition deviation.

- Explained bounded import parameterization repair, retaining its raw diagnostic. Did not claim a default unconfigured OCCT importer now passes or imply that numerical consistency is manufacturing accuracy.

- Kept the owner’s verified optional support link; removed inactive advertising placeholder copy from the portable page.

- Updated privacy text to cover external links and voluntary public issue reports without claiming that hosts keep no logs.

- Corrected the document title and increased small body/support copy for readability without replacing the visual design.



## Wording to avoid



Do not promise universal mesh conversion, perfect/identical reconstruction, recovered feature history, certified global deviation, automatic thread-standard identification, manufacturing-ready output, GPU acceleration or cloud conversion. Do not call the current hosted download 0.1.10. Do not turn the failed 0.01 mm fidelity check into a passing result.



## Release follow-up



To promote 0.1.10 as a public binary, package and validate its dependency/source notices, publish the actual ZIP and checksum, update `website/release.json`, and replace or explicitly version the older published sample. Source sync alone does not perform those release steps.


## 0.1.10 publication update

The follow-up release publishes the verified 0.1.10 Windows ZIP, matching expanded dependency source companion, corrected STEP example and checksums together on GitHub. The site now reports 0.1.10 and redirects the existing download URLs to those immutable assets. Earlier review notes above describe the pre-publication state; current page copy and release metadata supersede the old 0.1.5 download references. No Lovable deployment is implied.


## Meshmelt 0.1.12 user guidance and publication

The logo-complete release includes a user-first README and a detailed capabilities/limits document. The website overview preserves the enforced 50 MiB, 2 million input-triangle cleanup and 500,000 input-triangle conversion limits; source triangles and output CAD faces are distinct. Five historical recorded examples illustrate geometry-dependent runtime with explicit timing scopes; they are not fresh 0.1.12 performance guarantees. The final download metadata uses the rebuilt ZIP containing this guidance; its executable is unchanged from the previously logo/icon-verified build. Current release copy supersedes earlier publication-state notes above.
