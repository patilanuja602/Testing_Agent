"""One analysis snapshot, many explicit selections. Phase 2 never executes source."""
from __future__ import annotations
from argparse import Namespace
from pathlib import Path
import re
import uuid
from .paths import verify_job, selection_dir
from phase2.common import require, read_json, write_new, identity, file_sha, confined
from phase2.phase1_ingestion import build_selection_from_path, filter_selection_by_function_ids
from phase2.common import read_project_json
from phase2.cli import load_config, retrieval, run as phase2_run
from phase2.oracles import OracleRegistry
from phase2.preflight import readiness
from .reports import ensure_exports
from .knowledge_admin import validate_manifest
from phase2.store import verify_export
from .progressive import materialize_selection


def select(job, mode='all', threshold=None, upper_threshold=None):
    verify_job(job)
    return build_selection_from_path(job/'phase1_export.json',mode=mode,threshold=threshold,upper_threshold=upper_threshold)


def preflight(job, knowledge_root, config, mode='all', threshold=None, upper_threshold=None, *, exploratory=False):
    report=materialize_selection(job,mode,threshold,upper_threshold)
    return _preflight_report(job,report,knowledge_root,config,mode,threshold,upper_threshold,exploratory=exploratory)


def _preflight_report(job,report,knowledge_root,config,mode,threshold,upper_threshold,*,exploratory=False,function_id=None):
    sel=build_selection_from_path(report,mode=mode,threshold=threshold,upper_threshold=upper_threshold,allow_warning_candidates=exploratory)
    sel=filter_selection_by_function_ids(sel,function_id)
    cfg=load_config(config)
    validate_manifest(knowledge_root,confined(knowledge_root,cfg["corpus_manifest"]),confined(knowledge_root,cfg["oracle_manifest"]))
    ret,manifest=retrieval(knowledge_root,cfg,sel['project_name'],load_dense=False)
    om=read_json(confined(knowledge_root,cfg['oracle_manifest']))
    require(not any(d['approval_id']=='FIXTURE-ONLY' for d in manifest['documents']+om['rules']),'fixture approvals not allowed in real runs')
    return readiness(sel,job/'sources',ret,OracleRegistry(om,sel['project_name'],ret.chunks),cfg)


def _generate_unlocked(job, knowledge_root, config, mode='all', threshold=None, upper_threshold=None, *, exploratory=False, resume=False, trial="trial-001", readiness_output=None, multi_tick_manifest=None, function_id=None):
    require(isinstance(trial,str) and re.fullmatch(r"[A-Za-z0-9_-]{1,40}",trial), "invalid trial identifier")
    job=job.resolve(strict=True); knowledge_root=knowledge_root.resolve(strict=True); config=config.resolve(strict=True)
    report=materialize_selection(job,mode,threshold,upper_threshold,function_ids=function_id)
    pre=_preflight_report(job,report,knowledge_root,config,mode,threshold,upper_threshold,exploratory=exploratory,function_id=function_id)
    if readiness_output is not None:
        readiness_output=Path(readiness_output).resolve()
        require(readiness_output.is_relative_to((job/'preflight_attempts').resolve()),'readiness output must be in job preflight_attempts')
        write_new(readiness_output,pre)
    require(file_sha(report)==pre['export_sha256'],'source report changed after preflight')
    # Per-function gates, not a whole-selection veto. A source/evidence gap
    # remains a terminal diagnostic row; it must not suppress a valid neighbor.
    dispatch_count=pre['state_counts'].get('READY_FOR_MODEL_PROBE',0)+(pre['state_counts'].get('EVIDENCE_GAPS',0) if exploratory else 0)
    hard=[b for b in pre['blockers'] if b=='NO_SELECTED_FUNCTIONS' or
          (dispatch_count and b.startswith('MODEL_FILE'))]
    require(not hard,'preflight blocked: '+', '.join(hard))
    d=selection_dir(job,mode,threshold,upper_threshold); d.mkdir(mode=0o700,parents=True,exist_ok=True)
    # Bind resume to exact config and knowledge manifest content. Store also binds model/selection/code.
    cfg=load_config(config)
    cfg_hash=identity([file_sha(report),file_sha(config),file_sha(confined(knowledge_root,cfg['corpus_manifest'])),file_sha(confined(knowledge_root,cfg['oracle_manifest'])),str(knowledge_root),exploratory,str(multi_tick_manifest or ''),tuple(function_id or [])])
    d=d/(cfg_hash[:24]+"_"+trial);d.mkdir(mode=0o700,exist_ok=True)
    db=d/'run.sqlite';output=d/'run.json'
    if output.exists():
        require(resume,'completed run already exists; use resume to view')
        result=read_project_json(output);verify_export(result);ensure_exports(d);return d
    if db.exists(): require(resume,'interrupted run exists; explicitly request resume')
    write_new(d/f'preflight_{uuid.uuid4().hex}.json',pre)
    phase2_run(Namespace(report=report, root=knowledge_root, source_root=job/'sources',config=config, db=db, output=output,mode=mode,threshold=threshold,upper_threshold=upper_threshold,fixture=False,exploratory=exploratory,preflight_report=pre,multi_tick_manifest=multi_tick_manifest,function_id=function_id), emit_summary=False, project_report=True)
    result=read_project_json(output);verify_export(result)
    ensure_exports(d)
    return d

def generate(job, knowledge_root, config, mode='all', threshold=None, upper_threshold=None, *, exploratory=False, resume=False, trial="trial-001", readiness_output=None, multi_tick_manifest=None, function_id=None):
    from .simple_frontend import generation_lock
    with generation_lock():
        return _generate_unlocked(job,knowledge_root,config,mode,threshold,upper_threshold,
            exploratory=exploratory,resume=resume,trial=trial,readiness_output=readiness_output,
            multi_tick_manifest=multi_tick_manifest,function_id=function_id)
