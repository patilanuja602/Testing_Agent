"""Read-only readiness assessment. No generation, parser execution, or approval mutation.

A valid input is not sufficient for production authorization. The output is deliberately
an inventory of blockers, per-function gaps, and exact snapshot identities, not a pass
certificate. Optional dependencies and model API are probed separately by the operator.
"""
from __future__ import annotations
from collections import Counter
from pathlib import Path
from .common import ContractError, identity, require, string, digest, file_sha
from .context import function_context, make_messages
from .knowledge import applicable
from .source_verify import verify_selection


def readiness(selection, source_root: Path, retriever, oracles, config, *, fixture=False):
    verified = verify_selection(selection, source_root)
    blockers = []
    project = selection['project_name']
    metadata = selection['phase1_report_metadata']
    if metadata.get('files_failed') or metadata.get('errors') or metadata.get('skipped'):
        blockers.append('PHASE1_SOURCE_SCOPE_INCOMPLETE_OR_SKIPPED')
    rows = []
    for row in selection['rows']:
        entry = {k: row[k] for k in ('row_index','function_id','selection','ccn','readiness','reasons')}
        entry['reasons'] = list(entry['reasons'])
        if row['selection'] != 'selected':
            rows.append(entry)
            continue
        if row['readiness'] != 'ready_for_context':
            entry['state'] = 'BLOCKED_SOURCE_METADATA'
            rows.append(entry)
            continue
        check = verified.get(str(row['row_index']), {})
        entry['source_verification'] = check
        if check.get('status') != 'FILE_AND_BODY_BYTES_VERIFIED':
            entry['state'] = 'BLOCKED_SOURCE_BYTES'
            rows.append(entry)
            continue
        try:
            ctx = function_context(row, selection['phase1_export_sha256'], config.get('coverage_criteria'))
        except ContractError as exc:
            entry['state'] = 'BLOCKED_CONTEXT'; entry['reasons'].append(str(exc))
            rows.append(entry)
            continue
        f = ctx['function']
        chunks = [c for c in retriever.chunks if applicable(c, f, project)]
        requirements = [c for c in chunks if c.category == 'PROJECT_REQUIREMENT']
        rules = [r for r in oracles.rules if (r['function_id'],r['configuration'],r['function_snapshot_sha256']) == (f['function_id'],f['configuration'],ctx['function_snapshot_sha256'])]
        entry.update(function_snapshot_sha256=ctx['function_snapshot_sha256'],
                     configuration=f['configuration'], intent_target_count=len(ctx['obligations']),
                     applicable_requirement_ids=[c.evidence_id for c in requirements],
                     applicable_method_count=len(chunks)-len(requirements),
                     matching_oracle_rule_ids=[r['rule_id'] for r in rules],
                     first_target_prompt_utf8_bytes_without_evidence=sum(len(m['content'].encode('utf-8')) for m in make_messages(ctx,ctx['obligations'][:1],[],[],config['max_cases'])))
        # This byte count is diagnostic only; exact tokens require the real tokenizer.
        if not requirements: entry['reasons'].append('NO_APPROVED_PROJECT_REQUIREMENTS')
        if not rules: entry['reasons'].append('NO_SNAPSHOT_MATCHED_INDEPENDENT_ORACLE')
        entry['state'] = 'READY_FOR_MODEL_PROBE' if requirements and rules and not row['reasons'] else 'EVIDENCE_GAPS'
        rows.append(entry)
    states = dict(Counter(r.get('state',r['selection'].upper()) for r in rows))
    if not selection['counts']['selected']: blockers.append('NO_SELECTED_FUNCTIONS')
    if selection['counts']['unclassified']: blockers.append('UNCLASSIFIED_FUNCTIONS')
    if any(r.get('state','').startswith('BLOCKED') for r in rows): blockers.append('SELECTED_FUNCTIONS_BLOCKED')
    if states.get('EVIDENCE_GAPS'): blockers.append('BEHAVIORAL_EVIDENCE_OR_ORACLE_GAPS')
    if fixture: blockers.append('SYNTHETIC_FIXTURE_NOT_REAL_RELEASE')
    model = config['model']
    model_status = 'NOT_PROBED'
    if not fixture:
        require(model.get('backend')=='llama.cpp','real preflight requires llama.cpp config')
        try:
            p=Path(string(model.get('gguf_path'),'GGUF path',4096))
            require(p.is_absolute() and p.is_file() and p.suffix.lower()=='.gguf','absolute local GGUF required')
            require(file_sha(p)==digest(model.get('gguf_sha256'),'GGUF digest'),'GGUF hash mismatch')
            att=string(model.get('operator_attestation'),'operator attestation',4000)
            require(not att.startswith('REPLACE_'),'model deployment attestation incomplete')
            model_status='LOCAL_FILE_HASH_VERIFIED_SERVER_NOT_PROBED'
        except (ContractError,OSError) as exc:
            model_status='BLOCKED'; blockers.append('MODEL_FILE_OR_ATTESTATION_INVALID: '+str(exc))
    return {'status':'PREFLIGHT_ONLY_NOT_PRODUCTION_APPROVAL','project':project,'export_sha256':selection['phase1_export_sha256'],
            'selection_sha256':identity(selection),'selection_counts':selection['counts'],'source_verification_sha256':identity(verified),
            'state_counts':states,'blockers':blockers,'model_status':model_status,'dense_backend_status':'NOT_PROBED',
            'approved_chunk_count':len(retriever.chunks),'rows':rows,
            'note':'Byte counts are not token counts. No inference, embeddings, model downloads, or actual test execution performed.'}
