"""Isolated CAD edit probe; supervisor owns its explicit deadline."""
import argparse,faulthandler,json,os,sys,hashlib,importlib.util
from pathlib import Path

def main():
    p=argparse.ArgumentParser(__doc__);p.add_argument('--step',type=Path,required=True);p.add_argument('--reference',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--evaluator',type=Path);p.add_argument('--support-source',type=Path);p.add_argument('--reuse-input-import',action='store_true')
    a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    (a.output/'probe-process.json').write_text(json.dumps({'pid':os.getpid(),'step':str(a.step),'reference':str(a.reference)},indent=2),encoding='utf-8')
    faulthandler.enable();faulthandler.dump_traceback_later(60,repeat=True)
    if a.support_source:
        if not (a.support_source/'recovery/occ_tools.py').is_file():raise ValueError('Missing frozen qualification support source')
        sys.dont_write_bytecode=True
        sys.path.insert(0,str(a.support_source.resolve()))
    if a.evaluator:
        spec=importlib.util.spec_from_file_location('recovery._frozen_editability',a.evaluator)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        exercise_step=module.exercise_step_with_input_reuse if a.reuse_input_import else module.exercise_step
    else:
        from recovery.editability import exercise_step,exercise_step_with_input_reuse
        if a.reuse_input_import:exercise_step=exercise_step_with_input_reuse
    evaluator=Path(exercise_step.__code__.co_filename)
    (a.output/'evaluator-used.json').write_text(json.dumps({'path':str(evaluator),'sha256':hashlib.sha256(evaluator.read_bytes()).hexdigest(),'support_source':str(a.support_source.resolve()) if a.support_source else None,'input_import_reuse':a.reuse_input_import},indent=2),encoding='utf-8')
    try:
        result=exercise_step(a.step,a.output,a.reference)
        print(json.dumps({'operations':len(result['operations']),'all_passed':all(x['passed'] for x in result['operations'])}),flush=True)
    finally:faulthandler.cancel_dump_traceback_later()

if __name__=='__main__':main()
