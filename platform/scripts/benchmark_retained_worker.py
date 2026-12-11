#!/usr/bin/env python3
"""Native acceptance for the actual opt-in interactive worker (no model calls).
Uses the operator's verified v0.4.4 full baseline reports and same input hash.
No uploaded source is executed. Times include actual IPC, integrity and cache work.
"""
from __future__ import annotations
import argparse
import json
import statistics
import sys
from pathlib import Path
from time import perf_counter
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from integration.paths import create_job,verify_job
from integration.progressive import targets_for,assert_replay,materialize,materialize_selection,preview_readiness
from integration.retained_worker import WorkerClient
from phase2.common import require,read_json,write_new,file_sha
from phase2.phase1_ingestion import build_selection,MAX_BYTES
from phase2.common import read_bytes
from benchmark_phase1 import normalize


def compare(base,preview,actual,targets):
    assert_replay(normalize(base),normalize(actual))
    wanted=set(map(tuple,targets))
    def key(f):return(f['file'],f['language'],f['signature'])
    for b,p,a in zip(base['functions'],preview['functions'],actual['functions']):
        require(normalize(a)==normalize(b if key(a) in wanted else p), 'metadata/scope mismatch: '+a['signature'])


def run(args):
    evidence={'status':'RUNNING','trials':[],'input_sha256':file_sha(args.input), 'reference':str(args.reference),
              'notes':['Native interactive worker timing; no model inference.','Same input and historical verified baseline; filesystem cache not controlled.','Top 5 is metadata benchmark scope, not a guarantee of Phase 2 eligibility.']}
    try:
        ref=read_json(args.reference);require(ref['status']=='PASS_BASELINE_EQUIVALENCE','reference benchmark not passed')
        require(evidence['input_sha256'] in ref['input_sha256'].values(),'input hash differs from reference')
        originals=[r for r in ref['runs'] if r['variant']=='baseline'];require(originals,'missing reference baseline')
        for i in range(args.repeat):
            original=Path(originals[i%len(originals)]['report']).resolve(strict=True)
            verify_job(original.parent);base=read_json(original)
            job=create_job(ROOT/'runs');trial={'job':str(job),'iteration':i+1};evidence['trials'].append(trial)
            client=None
            try:
                start=perf_counter();client,ready=WorkerClient.start({'job':str(job),'inputs':[str(args.input)],'project':base['project_name'],'languages':base['selected_languages'],'flags':args.flags,'paths':None})
                trial.update(preview_wall_s=perf_counter()-start,preview=ready)
                require(client is not None and ready.get('retained'),'retention unavailable: '+str(ready))
                verify_job(job);preview=read_json(job/'phase1_export.json');assert_replay(normalize(base),normalize(preview))
                require(ready['counts']['semantic_functions']==0,'preview performed semantic enrichment')
                ordered=sorted((f for f in preview['functions'] if f['ccn'] is not None),key=lambda f:-f['ccn'])
                require(len(ordered)>=args.top,'insufficient functions for top scope')
                top=targets_for(ordered[:args.top]);one=targets_for(ordered[:1])
                def request(targets,name):
                    t=perf_counter();r=client.call({'op':'targets','targets':targets});trial[name+'_wall_s']=perf_counter()-t
                    require(r['status']=='OK','worker request failed');p=Path(r['report']);verify_job(p.parent)
                    compare(base,preview,read_json(p),targets);trial[name]=r
                    require(r['counts']['compiler_opens']==ready['counts']['compiler_opens'] and r['counts']['ast_inventories']==ready['counts']['ast_inventories'],'worker repeated native compiler or inventory')
                    return p
                first=request(one,'first_inspection');group=request(top,'group_after_inspection');repeat=request(top,'repeat_group')
                require(group==repeat,'group cache identity changed');require(trial['repeat_group']['counts']==trial['group_after_inspection']['counts'],'repeat group performed extra analysis')
                # Exercise the same eligibility-filtered selection path used by Generate.
                readiness=preview_readiness(preview,'all');trial['preview_readiness']=readiness['counts']
                potential=[r for r in readiness['rows'] if r['state'] in ('SEMANTIC_ENRICHMENT_REQUIRED','SOURCE_FACTS_READY_FOR_PREFLIGHT')]
                require(potential,'no potentially eligible generation scope');ccn=max(r['ccn'] for r in potential)
                selection=build_selection(read_bytes(job/'phase1_export.json',MAX_BYTES),mode='range',threshold=ccn,upper_threshold=ccn)
                rows=[r['phase1_function'] for r in selection['rows'] if r['selection']=='selected' and r['ccn'] is not None and 'ANALYSIS_REVIEW_REQUIRED' not in r['reasons'] and 'CONFIGURATION_SNAPSHOT_REVIEW_REQUIRED' not in r['reasons']]
                t=perf_counter();actual=client.call({'op':'materialize','mode':'range','threshold':ccn,'upper_threshold':ccn});trial['generation_scope_wall_s']=perf_counter()-t
                require(actual['status']=='OK','worker selection failed');p=Path(actual['report']);verify_job(p.parent);compare(base,preview,read_json(p),targets_for(rows));trial['generation_scope']=actual
                require(actual['counts']['compiler_opens']==ready['counts']['compiler_opens'] and actual['counts']['ast_inventories']==ready['counts']['ast_inventories'],'generation scope repeated native analysis')
                client.close();client=None
                # Verify immutable handoff remains usable once native objects have been destroyed.
                require(materialize(job,top)==group,'post-close group cache changed');require(materialize_selection(job,'range',ccn,ccn)==p,'post-close generation cache changed')
                trial['status']='MATCH';trial['post_close_handoff']='MATCH'
            finally:
                if client is not None:client.close()
        evidence['status']='PASS_INTERACTIVE_WORKER_EQUIVALENCE'
        evidence['median_wall_s']={k:statistics.median(r[k] for r in evidence['trials']) for k in ('preview_wall_s','first_inspection_wall_s','group_after_inspection_wall_s','repeat_group_wall_s','generation_scope_wall_s')}
    except Exception as exc:evidence['status']='FAIL_OR_BLOCKED';evidence['failure']=f'{type(exc).__name__}: {exc}'
    write_new(args.output,evidence);print(json.dumps({k:v for k,v in evidence.items() if k!='trials'},indent=2));return 0 if evidence['status'].startswith('PASS') else 2

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('input',type=Path);p.add_argument('--reference',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--flags',default='');p.add_argument('--repeat',type=int,default=3);p.add_argument('--top',type=int,default=5);args=p.parse_args();require(1<=args.repeat<=10 and 1<=args.top<=100,'invalid benchmark scope');args.input=args.input.resolve(strict=True);args.reference=args.reference.resolve(strict=True);require(not args.output.exists(),'output exists');sys.exit(run(args))
