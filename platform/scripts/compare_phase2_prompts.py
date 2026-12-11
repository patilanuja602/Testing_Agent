#!/usr/bin/env python3
"""Compare old/new prompt sizes using the existing local tokenizer; no generation."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'Phase2/src'))
from phase2.common import identity, read_json, require, write_new
from phase2.context import make_messages, legacy_project_facts, project_facts
from phase2.prompt_projection import expand_facts
from phase2.model import LocalLlama
from phase2.cli import load_config
from phase2.store import verify_export


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',type=Path,required=True,help='Completed trial-002 run.json (not trial-005 partial snapshot)')
    p.add_argument('--config',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--row',type=int,default=8)
    a=p.parse_args()
    require(not a.output.exists(),'output already exists')
    run=read_json(a.run); verify_export(run)
    cfg=load_config(a.config); m=cfg['model']; snapshot=run['snapshot']
    require(not snapshot['approved_evidence_ids'],'comparison requires the original zero-evidence run')
    require(m['backend']=='llama.cpp' and Path(m['gguf_path']).is_absolute(),'absolute local GGUF config required')
    require(m['gguf_sha256']==snapshot['model']['local_gguf_sha256'],'different model weights')
    require(m['max_output']==snapshot['model']['max_output'],'different output budget; comparison must hold it constant')
    result=next(r for r in run['results'] if r['row_index']==a.row)
    ctx=result['source_snapshot']; targets=result['intent_targets']
    require(identity(ctx['function'])==ctx['function_snapshot_sha256'],'source snapshot mismatch')
    require(not any('required_evidence_id' in t for t in targets),'cannot reconstruct missing mandatory evidence')
    require(expand_facts(project_facts(ctx))==legacy_project_facts(ctx),'fact projection mismatch')
    model=LocalLlama(m['url'],m['alias'],Path(m['gguf_path']),m['gguf_sha256'],m['context_size'],m['max_output'],m['timeout'],m['seed'])
    require(model.snapshot['chat_template_sha256']==snapshot['model']['chat_template_sha256'],'chat template mismatch')
    groups=[[]]+[targets[i:i+cfg['batch_size']] for i in range(0,len(targets),cfg['batch_size'])]
    results=[]
    for group in groups:
        row={'target_ids':[t['id'] for t in group]}
        for label,legacy in [('legacy',True),('compact',False)]:
            messages=make_messages(ctx,group,[],max_cases=cfg['max_cases'],legacy=legacy)
            row[label]={'tokens':model.count(messages),'characters':sum(len(m['content']) for m in messages)}
        results.append(row)
    maximum={label:max(r[label]['tokens'] for r in results[1:]) for label in ('legacy','compact')}
    fixed={label:results[0][label]['tokens'] for label in ('legacy','compact')}
    minimum={label:maximum[label]+model.max_output+32 for label in maximum}
    report={'status':'TOKENIZER_COMPARISON_NO_COMPLETIONS','function_id':result['function_id'],'source_snapshot_sha256':ctx['function_snapshot_sha256'],
            'fact_roundtrip_exact':True,'model':model.snapshot,'batch_size':cfg['batch_size'],'max_cases':cfg['max_cases'],'output_budget':model.max_output,
            'fixed_tokens':fixed,'max_initial_batch_tokens':maximum,'minimum_context_initial_batches':minimum,
            'fits_4096_initial_batches':{label:n<=4096 for label,n in minimum.items()},'batches':results,
            'notes':['No inference or speed/accuracy measurement. Initial prompts only; retries and evidence may need more context.','Full source facts remain in original snapshots; no source or evidence removed from validation.']}
    write_new(a.output,report)
    print(json.dumps({k:report[k] for k in ('status','fixed_tokens','max_initial_batch_tokens','minimum_context_initial_batches','fits_4096_initial_batches')},indent=2))

if __name__=='__main__':
    main()
