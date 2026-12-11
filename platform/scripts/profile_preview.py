#!/usr/bin/env python3
"""Profile the real preview path on the installed pinned compiler environment.
Profiling alters timing; do not compare profiled wall time with normal benchmark time.
"""
import argparse,cProfile,pstats,sys
from pathlib import Path
from time import perf_counter
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from integration.paths import create_job,verify_job
from integration.analyze import analyze_job
from phase2.common import require,file_sha,write_new

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('input',type=Path);p.add_argument('--output',type=Path,required=True);p.add_argument('--project',default='libmodbus');p.add_argument('--language',action='append',choices=['C','C++']);p.add_argument('--flags',default='');args=p.parse_args();args.input=args.input.resolve(strict=True);require(not args.output.exists(),'output exists')
    job=create_job(ROOT/'runs');prof=cProfile.Profile();start=perf_counter();out={'job':str(job),'input_sha256':file_sha(args.input),'notes':['Instrumented wall time includes profiler overhead. Cumulative timings overlap; do not add them.']}
    try:
        prof.enable();manifest=analyze_job(job,[args.input],args.project,args.language or ['C'],flags=args.flags,fast_display=True,progressive=True);prof.disable();verify_job(job);out.update(status='PROFILE_COMPLETE',stages=manifest['timings_s'])
    except Exception as exc:prof.disable();out.update(status='FAIL_OR_BLOCKED',failure=f'{type(exc).__name__}: {exc}')
    out['instrumented_wall_s']=perf_counter()-start;stats=pstats.Stats(prof).stats
    def rows(index):
        return [{'file':k[0],'line':k[1],'function':k[2],'primitive_calls':v[0],'total_calls':v[1],'exclusive_s':v[2],'cumulative_s':v[3]} for k,v in sorted(stats.items(),key=lambda item:-item[1][index])[:60]]
    out['top_exclusive']=rows(2);out['top_cumulative']=rows(3);write_new(args.output,out);print(out['status']);return 0 if out['status']=='PROFILE_COMPLETE' else 2
if __name__=='__main__':raise SystemExit(main())
