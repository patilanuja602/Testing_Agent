"""Separate preparation from approval. No document is made eligible merely by extraction."""
from __future__ import annotations
from pathlib import Path
import csv
from .paths import ROOT, save_new_bytes
from phase2.common import require, write_new, read_json, file_sha, confined, sha, identity, string
from phase2.extraction import extract_draft
from phase2.knowledge import load_corpus
from phase2.oracles import OracleRegistry


def initialize(root: Path, project: str):
    require(isinstance(project,str) and project.strip() and len(project)<=200,'project required')
    root.mkdir(mode=0o700,parents=True,exist_ok=False)
    (root/'originals').mkdir(mode=0o700);(root/'drafts').mkdir(mode=0o700)
    write_new(root/'corpus.json',{'version':'1.0','project':project,'documents':[]})
    write_new(root/'oracles.json',{'version':'1.0','project':project,'rules':[]})
    cfg=read_json(ROOT/'Phase2/config/local_config.template.json')
    write_new(root/'config.json',cfg)


def draft_document(root: Path, source: Path, document_id: str, *, authorization: str, remediation: str=''):
    string(authorization,'extraction authorization',1000)
    require(not authorization.startswith('REPLACE_'),'explicit extraction authorization required')
    require(bool(document_id) and document_id.isascii() and all(c.isalnum() or c in '-_' for c in document_id),'safe document ID required')
    source=source.resolve(strict=True);root=root.resolve(strict=True)
    quarantine=(ROOT/'knowledge_base/quarantine').resolve()
    historical=None
    if source.is_relative_to(quarantine):
        with (quarantine/'08_Download_Reports/PUBLIC_RAG_CORPUS_INGESTION_ALLOWLIST_v1.2.csv').open(encoding='utf-8-sig',newline='') as f:
            rows=list(csv.DictReader(f))
        historical=next((r for r in rows if (quarantine/r['category']/r['filename']).resolve()==source),None)
        require(historical is not None,'governance or non-corpus file cannot be drafted')
        require(historical['ingestion_decision']!='EXCLUDE','excluded source must not be ingested')
        require(document_id==historical['document_id'],'historical document ID mismatch')
        require(file_sha(source)==historical['sha256'],'quarantine hash mismatch')
        require(bool(remediation.strip()),'record owner-authorized remediation for historical HOLD/CONDITIONAL source before extraction')
    text,report=extract_draft(source)
    original_rel=f'originals/{document_id}{source.suffix.lower()}'
    extracted_rel=f'drafts/{document_id}.md'
    review_path=root/'drafts'/f'{document_id}.review.json'
    require(not any((root/p).exists() for p in (original_rel,extracted_rel)) and not review_path.exists(),'draft already exists')
    from phase2.common import read_bytes
    save_new_bytes(root/original_rel,read_bytes(source));save_new_bytes(root/extracted_rel,text.encode())
    require(file_sha(root/original_rel)==report['original_sha256'],'source changed during extraction')
    project=read_json(root/'corpus.json')['project']
    # This file is intentionally NOT a runtime manifest. Sections are proposals, not approvals.
    review={'status':'DRAFT_NOT_APPROVED','authorization_record':authorization,'remediation_record':remediation,'historical_allowlist':historical,'extraction_report':report,
        'document':{'document_id':document_id,'version':'1','category':'REPLACE_WITH_PROJECT_REQUIREMENT_COMPANY_METHOD_OR_PUBLIC_METHOD','project':project,
        'languages':['C','C++'],'function_ids':[],'configurations':[],'original_path':original_rel,'original_sha256':report['original_sha256'],
        'extracted_path':extracted_rel,'extracted_sha256':report['extracted_sha256'],'license':'REPLACE_WITH_APPROVED_LICENSE','status':'DRAFT','reviewer':'REPLACE_WITH_AUTHORIZED_REVIEWER','approval_id':'REPLACE_WITH_APPROVAL_RECORD','sections':[]}}
    write_new(review_path,review)
    return review_path


def validate_manifest(root: Path, manifest: Path, oracle_path: Path):
    data=read_json(manifest); project=data['project']
    for d in data['documents']:
        for key in ('license','reviewer','approval_id'):
            value=string(d[key],key,1000);require(not value.startswith('REPLACE_') and value!='FIXTURE-ONLY','placeholder or fixture document approval')
        require(all(s['locator']!='REVIEW_REQUIRED' for s in d['sections']),'section locators must be reviewed')
    chunks=load_corpus(root,data,project=project)
    om=read_json(oracle_path)
    for rule in om['rules']:
        for key in ('reviewer','approval_id'):
            value=string(rule[key],key,1000);require(not value.startswith('REPLACE_') and value!='FIXTURE-ONLY','placeholder or fixture oracle approval')
    reg=OracleRegistry(om,project,chunks)
    return {'status':'STRUCTURALLY_VALID_OPERATOR_APPROVALS_NOT_INDEPENDENTLY_AUTHENTICATED','project':project,'documents':len(data['documents']),'chunks':len(chunks),'oracle_rules':len(reg.rules),'manifest_sha256':identity(data),'oracle_manifest_sha256':identity(om),'evidence':[{'evidence_id':c.evidence_id,'document_id':c.document_id,'section':c.section,'locator':c.locator,'category':c.category} for c in chunks]}
