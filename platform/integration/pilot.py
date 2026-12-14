"""One explicitly non-client reference pilot with a hand-authored independent oracle.
The pilot uses real Clang and real local inference if available; never client approval.
"""
from pathlib import Path
from copy import deepcopy
from .paths import ROOT, create_job, save_new_bytes
from .analyze import analyze_job
from .knowledge_admin import initialize
from .workflow import select
from phase2.common import require, read_json, file_sha, identity, write_new, string
from phase2.source_verify import verify_selection
from phase2.context import function_context
from phase2.knowledge import load_corpus

PROJECT='INTEGRATION_PILOT_NOT_CLIENT'

def prepare(runs:Path, authorization:str, report_threshold:int=3):
    require(bool(string(authorization,'pilot authorization',1000).strip()) and not authorization.startswith('REPLACE_'),'pilot authorization required')
    src=ROOT/'Phase2/examples/synthetic';job=create_job(runs)
    analyze_job(job,[src/'bounded_add.c'],PROJECT,['C'],report_threshold,'-std=c11')
    sel=select(job);require(sel['counts']['selected']==1 and sel['counts']['ready_for_context']==1,'pilot source requires review; inspect report')
    row=sel['rows'][0];require(verify_selection(sel,job/'sources')['0']['status']=='FILE_AND_BODY_BYTES_VERIFIED','pilot bytes not verified')
    ctx=function_context(row,sel['phase1_export_sha256']);f=ctx['function']
    require(f['file']=='bounded_add.c' and f['function']=='bounded_add','unexpected pilot function')
    root=job/'knowledge';initialize(root,PROJECT)
    # Synthetic specification, separately authored and shipped with candidate, not inferred from source.
    data=(src/'requirements.md').read_bytes();save_new_bytes(root/'originals/pilot_requirements.md',data);save_new_bytes(root/'drafts/pilot_requirements.md',data)
    doc=deepcopy(read_json(src/'corpus.json')['documents'][0]);doc.update(project=PROJECT,function_ids=[f['function_id']],configurations=[f['configuration']],approval_id='PILOT-ONLY-NOT-CLIENT',reviewer='BUILT_IN_SYNTHETIC_SPECIFICATION',original_path='originals/pilot_requirements.md',extracted_path='drafts/pilot_requirements.md')
    manifest={'version':'1.0','project':PROJECT,'documents':[doc]}
    # replace only the newly created empty templates, retaining them under alternate names
    (root/'corpus.json').rename(root/'corpus.empty.json');write_new(root/'corpus.json',manifest)
    evidence=load_corpus(root,manifest,project=PROJECT)[0].evidence_id
    rule=deepcopy(read_json(src/'oracles.json')['rules'][0]);rule.update(function_id=f['function_id'],configuration=f['configuration'],function_snapshot_sha256=ctx['function_snapshot_sha256'],evidence_ids=[evidence],approval_id='PILOT-ONLY-NOT-CLIENT',reviewer='BUILT_IN_SYNTHETIC_SPECIFICATION')
    (root/'oracles.json').rename(root/'oracles.empty.json');write_new(root/'oracles.json',{'version':'1.0','project':PROJECT,'rules':[rule]})
    # Gold stimuli are authored before inference, not selected from model responses.
    gold=deepcopy(read_json(src/'case_gold.json'));gold['functions'][0].update(function_id=f['function_id'],function_snapshot_sha256=ctx['function_snapshot_sha256'])
    write_new(root/'case_gold.json',gold)
    retrieval_gold=deepcopy(read_json(src/'retrieval_gold.json'))
    for q in retrieval_gold:
        q['function']=f
        if q['relevant_ids']:q['relevant_ids']=[evidence]
    write_new(root/'retrieval_gold.json',retrieval_gold)
    write_new(job/'pilot_attestation.json',{'status':'SYNTHETIC_SPECIFICATION_REAL_RUNTIME_PILOT_NOT_CLIENT','operator_authorization':authorization,'source_sha256':file_sha(src/'bounded_add.c'),'requirement_sha256':file_sha(src/'requirements.md')})
    return {'job':str(job),'knowledge':str(root),'config':str(root/'config.json'),'status':'PILOT_PREPARED_CONFIGURE_MODEL_BEFORE_GENERATION'}
