# Standalone source snapshot

This repository contains the Meshmelt application subtree, its tests,
third-party notices and published sample files. The hosted marketing site is
maintained separately in Lovable. This repository does not include the parent
research application's source or Git history.

- Original standalone snapshot: local version **0.1.10**.
- Current main source: **0.1.13-rc.23**.
- Public Windows binary linked by the website: **0.1.10 preliminary**, packaged from the verified
  `0.1.10-local-smooth-bolt` executable; see the versioned release manifest.
- Development source directory: `apps/mesh-to-cad`.
- Development branch: `codex/mesh-import-performance`.
- Last committed parent baseline: `7e83075363668729052c958578192e8ae8ab6e94`.
  The snapshot additionally includes the reviewed 0.1.10 working-tree changes;
  that parent commit alone is not the complete application snapshot.
- Publication repository: <https://github.com/camchatt/Meshmelt>.

Runtime environments, user CAD inputs and candidates, caches, generated build
outputs, release ZIPs, credentials, and hosted deployment identifiers are
excluded. The two included sample meshes retain their individual provenance
and license. Historical release JSON uses repository-relative artifact paths.

The optional mechanical benchmark catalog requires an explicitly supplied
reference CAD fixture directory. Its unit test creates a known through-hole
model parametrically, so normal tests do not depend on the parent repository.

See [the application licensing status](../LICENSE.md) and each component's
own notices. Making this source public does not select an app-wide open-source
license.
