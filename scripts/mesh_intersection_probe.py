"""Run the Meshmelt source-crossing diagnostic without changing geometry."""
from pathlib import Path
import argparse,hashlib,json
from recovery.mesh_intersections import nonadjacent_crossings

def main():
    from mesh2cad.segment import load_mesh
    p=argparse.ArgumentParser(__doc__);p.add_argument('mesh',type=Path);p.add_argument('--output',type=Path,required=True);p.add_argument('--max-hits',type=int,default=100);args=p.parse_args()
    if args.output.exists():raise FileExistsError('Preserve earlier evidence; choose a new output')
    before=hashlib.sha256(args.mesh.read_bytes()).hexdigest();report=nonadjacent_crossings(load_mesh(str(args.mesh)),args.max_hits)
    report.update(source=str(args.mesh.resolve()),source_sha256=before,source_immutable=hashlib.sha256(args.mesh.read_bytes()).hexdigest()==before,scope='Diagnostic only; admission and conversion tolerances unchanged')
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2));print(json.dumps({k:v for k,v in report.items() if k!='hits'}));print('intersections',len(report['hits']))

if __name__=='__main__':main()
