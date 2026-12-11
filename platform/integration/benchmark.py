"""Comparable retrieval modes and held-out structured-case release gates."""
from pathlib import Path
from time import perf_counter
from phase2.common import require, read_json, write_new, identity
from phase2.cli import load_config, retrieval
from phase2.benchmark import retrieval_metrics, case_metrics
from phase2.store import verify_export


def compare_retrieval(root, config, gold, project, k=5, modes=('lexical','dense','hybrid')):
    cfg=load_config(config); queries=read_json(gold); rows=[]
    for mode in modes:
        variant={**cfg,'retrieval_mode':mode}
        if mode!='lexical': require('dense' in variant,'dense model configuration required')
        start=perf_counter(); ret,manifest=retrieval(root,variant,project); load=perf_counter()-start
        start=perf_counter(); result=retrieval_metrics(ret,queries,project,mode,k); elapsed=perf_counter()-start
        rows.append({'mode':mode,'startup_seconds':load,'evaluation_seconds':elapsed,'mean_query_seconds':elapsed/len(queries),'metrics':result,'dense_snapshot':getattr(ret.dense,'snapshot',None) if getattr(ret,'dense',None) else None})
    return {'status':'MEASURED_ON_SUPPLIED_JUDGED_SET_NOT_PRODUCTION_APPROVAL','gold_sha256':identity(queries),'corpus_manifest_sha256':identity(manifest),'k':k,'project':project,'results':rows}


def compare_cases(run_paths, gold_path, target=0.95):
    require(0<target<1,'target must be in (0,1)')
    gold=read_json(gold_path); rows=[]; baseline=None
    for p in run_paths:
        run=read_json(p);verify_export(run)
        snap=run['snapshot'];
        key=(snap['project'],snap['phase1_export_sha256'],snap['selection_sha256'])
        if baseline is None:baseline=key
        require(key==baseline,'different source/selection: not comparable')
        m=case_metrics(run,gold); s=m['oracle_checked_subset']; real=snap['model']['backend']=='llama.cpp-loopback'
        # Require both completeness and correctness, not just precision on accepted easy cases.
        gate=real and s['function_success_on_gold']>target and s['gold_recall']>target and (s['matched_expectation_accuracy'] or 0)>target and s['unmatched']==0 and not m['selected_functions_without_gold']
        rows.append({'run':str(p),'model':snap['model'],'corpus_manifest_sha256':snap['corpus_manifest_sha256'],'metrics':m,'finite_gold_gate_pass':gate,'fixture':not real})
    return {'status':'STRUCTURED_CASE_BENCHMARK_ONLY_PHASE3_EXECUTION_NOT_MEASURED','gold_sha256':identity(gold),'strict_target':target,'results':rows,'limitations':['A finite gold set does not prove semantic completeness. Extra candidates require independent judgement.','No C/C++ execution, coverage or mutation testing performed.','Production approval requires representative independent held-out data, environmental validation, security review and human sign-off.']}
