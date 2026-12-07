"""mesh2cad: rebuild a smooth, editable CAD solid (STEP) from an STL/3MF/OBJ mesh.

    python -m mesh2cad part.stl part.step [--report report.json] [-v]
"""
import argparse, json, sys, time
from collections import Counter


def verify_step(path):
    """Re-read the written STEP and check it is one valid, closed solid."""
    from OCP.STEPControl import STEPControl_Reader
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_SOLID, TopAbs_EDGE, TopAbs_FACE
    r = STEPControl_Reader()
    if int(r.ReadFile(str(path))) != 1:
        return {"closed_solid": False, "valid": False, "free_edges": -1, "faces": 0}
    r.TransferRoots()
    shp = r.OneShape()
    def count(s, k):
        ex, n = TopExp_Explorer(s, k), 0
        while ex.More():
            n += 1; ex.Next()
        return n
    fb = ShapeAnalysis_FreeBounds(shp, 1e-3)
    free = count(fb.GetClosedWires(), TopAbs_EDGE) + count(fb.GetOpenWires(), TopAbs_EDGE)
    valid = BRepCheck_Analyzer(shp).IsValid()
    solids = count(shp, TopAbs_SOLID)
    return {"closed_solid": bool(solids >= 1 and free == 0 and valid), "valid": bool(valid),
            "free_edges": free, "faces": count(shp, TopAbs_FACE)}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mesh2cad", description=__doc__.splitlines()[0])
    ap.add_argument("input", help="mesh file (STL, 3MF, OBJ, PLY)")
    ap.add_argument("output", help="STEP file to write")
    ap.add_argument("--report", help="write a JSON report here")
    ap.add_argument("--tol", type=float, help="fit tolerance in model units (default 1e-4 x size)")
    ap.add_argument("--debug-json", help="write mesh + region labels (for visual checks)")
    ap.add_argument("--no-freeform", action="store_true", help="leave unfitted areas as flat facets")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)

    import numpy as np
    from .segment import Segmenter, load_mesh, flag_unresolved
    from .brep import Builder, write_step
    t0 = time.time()
    m = load_mesh(a.input)
    seg = Segmenter(m, tol=a.tol, verbose=a.verbose)
    regions = seg.run()
    flag_unresolved(seg, regions)
    if not a.no_freeform:
        from .freeform import make_freeform
        regions = make_freeform(seg, regions, verbose=a.verbose)
        for r in regions:
            if r.tris is None:
                r.tris = np.concatenate([seg.ptris[p] for p in r.patches])
        flag_unresolved(seg, regions)
    t1 = time.time()

    def build(regions):
        # B-spline faces may carry the edge tolerance they need; if the solid then won't close
        # cleanly, build again with the strict rule (those faces fall back to facets instead)
        bb = Builder(m, regions, seg.tol, verbose=a.verbose)
        sh = bb.build()
        if not bb.report.get("solid") and any(r.kind == "bspline" for r in regions):
            b2 = Builder(m, regions, seg.tol, verbose=a.verbose, relaxed=False)
            sh2 = b2.build()
            if b2.report.get("solid") or b2.report["faces_fallback"] <= bb.report["faces_fallback"]:
                return b2, sh2
        return bb, sh

    b, shape = build(regions)
    if b.report["faces_fallback"] and not a.no_freeform:
        # regions the builder could not turn into faces are usually made-up fits on a freeform
        # blend: hand them (with their tiny neighbours) to the B-spline fitter and build again
        from .freeform import make_freeform
        failed = {f["region"] for f in b.report["fallback_regions"]}
        new = make_freeform(seg, regions, verbose=a.verbose, extra_seeds=failed)
        if new is not regions:
            regions = new
            for r in regions:
                if r.tris is None:
                    r.tris = np.concatenate([seg.ptris[p] for p in r.patches])
            flag_unresolved(seg, regions)
            b2, shape2 = build(regions)
            # a closed solid first, then the fewer faces left as facets
            key = lambda bb: (not bb.report.get("solid"), bb.report["faces_fallback"])
            if key(b2) <= key(b):
                b, shape = b2, shape2
    ok = write_step(shape, a.output)
    t2 = time.time()
    check = verify_step(a.output)
    area = m.area_faces
    tot = float(area.sum())
    unres = [r for r in regions if getattr(r, "unresolved", False)]
    rep = {
        "input": a.input, "output": a.output, "triangles": int(len(m.faces)),
        "unresolved_faces": len(unres),
        "unresolved_area_pct": round(100 * float(sum(area[r.tris].sum() for r in unres)) / tot, 2),
        "curved_area_pct": round(100 * float(sum(area[r.tris].sum() for r in regions if r.kind != "plane")) / tot, 2),
        "watertight_input": bool(m.is_watertight),
        "regions": len(regions), "surfaces": dict(Counter(r.kind for r in regions)),
        "tolerance": seg.tol, "segment_s": round(t1 - t0, 2), "build_s": round(t2 - t1, 2),
        **b.report,
        "closed_solid": check["closed_solid"], "step_faces": check["faces"], "step_valid": check["valid"],
    }
    surf = ", ".join(f"{v} {k}" for k, v in sorted(rep["surfaces"].items()))
    print(f"{a.output}: {rep['regions']} faces ({surf}); "
          f"{'closed solid' if rep['closed_solid'] else ('OPEN shell' if check['free_edges'] else 'shell with errors')}; "
          f"{rep['faces_fallback']} faces kept as facets; {t2 - t0:.1f}s", file=sys.stderr)
    if a.verbose:
        print(json.dumps(rep, indent=1, default=str))
    if a.report:
        json.dump(rep, open(a.report, "w"), indent=1, default=str)
    if a.debug_json:
        import numpy as np
        lab = np.full(len(m.faces), -1)
        for i, r in enumerate(regions):
            lab[r.tris] = i
        json.dump({"V": m.vertices.round(6).tolist(), "F": m.faces.tolist(), "region": lab.tolist(),
                   "regions": [{"kind": r.kind, "unresolved": bool(getattr(r, "unresolved", False)),
                                "params": {k: (v.tolist() if hasattr(v, "tolist") else v)
                                           for k, v in r.prim.params().items()}} for r in regions]},
                  open(a.debug_json, "w"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
