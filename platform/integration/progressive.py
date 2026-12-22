"""Immutable progressive preview -> selected metadata replay.

The original source upload and compile database are replayed, not reconstructed.
No native cursor is serialized or retained across worker lifetimes. Default mode
uses a second isolated compiler pass; the opt-in retained worker can populate the
same verified materialization cache without a second native inventory.
"""
from pathlib import Path
from collections import Counter
import fcntl
import shutil
from .paths import verify_job, create_job
from phase2.common import require, read_json, file_sha, identity, confined, write_new, read_project_json
from phase2.phase1_ingestion import build_selection, build_selection_from_path, filter_selection_by_function_ids

PREVIEW='DEFERRED_PREVIEW'
# These fields are not dependent on semantic enrichment. Compare in source order
# including warnings, configuration and exact identity, not merely total counts.
CORE_FIELDS=('function_id','function','file','language','signature','configuration','kind',
             'ccn','start_line','end_line','nloc','parameters','token_count','analysis_status',
             'threshold_status','warnings','notes')


def targets_for(rows):
    return sorted({(f['file'], f['language'], f['signature']) for f in rows})


def core_projection(report):
    return [[f.get(k) for k in CORE_FIELDS] for f in report['functions']]


def assert_replay(preview, materialized):
    require(preview['project_name']==materialized['project_name'],'replay project differs')
    require(core_projection(preview)==core_projection(materialized),
            'analysis changed on metadata replay; analyze again with stable build configuration')
    for k in ('files_uploaded','files_analyzed','files_failed','errors','skipped','summary','selected_languages','threshold'):
        require(preview.get(k)==materialized.get(k), 'analysis scope changed during replay: '+k)
    def file_facts(r):
        return [{k:v for k,v in f.items() if k!='duration_s'} for f in r.get('file_results',[])]
    require(file_facts(preview)==file_facts(materialized),'file-level build facts changed during replay')


def _verified_inputs(job, manifest):
    inputs=[]
    for item in manifest['replay_inputs']:
        p=confined(job,item['path'])
        require(p.is_relative_to((job/'analysis_inputs').resolve()),'unexpected replay input location')
        require(file_sha(p)==item['sha256'],'original analysis input changed: '+item['path'])
        inputs.append(p)
    require(bool(inputs),'original analysis inputs missing')
    return inputs


def _verify_retained_preview(job, manifest):
    if 'retained_preview_dependencies_sha256' in manifest:
        from .retained_worker import verify_dependency_evidence
        verify_dependency_evidence(job,job,manifest['retained_preview_dependencies_sha256'],name='retained_preview_dependencies.json')


def materialize(job, targets, *, _builder=None):
    """Return a full or selectively enriched immutable report path. No LLM/RAG."""
    job=job.resolve(strict=True)
    manifest=verify_job(job)
    report_path=job/'phase1_export.json'
    if manifest.get('metadata_stage')!=PREVIEW:
        return report_path
    preview=read_project_json(report_path)
    _verify_retained_preview(job,manifest)
    targets=sorted({tuple(t) for t in targets})
    require(set(targets)<=set(targets_for(preview['functions'])),'metadata target not in preview')
    require(bool(targets),'no metadata targets')
    inputs=_verified_inputs(job,manifest)
    key=identity({'parent_report':manifest['report_sha256'],'targets':targets,'implementation':'0.4.5'})
    root=job/'materializations';root.mkdir(mode=0o700,exist_ok=True)
    dest=root/key
    # Single writer for this job, including simultaneous UI inspection/generation.
    with (root/'.lock').open('a+b') as lock:
        fcntl.flock(lock.fileno(),fcntl.LOCK_EX)
        if not dest.exists():
            from .analyze import analyze_job
            staging=create_job(root)
            try:
                build = _builder or analyze_job
                m=build(staging,inputs,manifest['project'],manifest['languages'],
                    manifest['report_threshold'],manifest['build_flags'],manifest['selected_paths'],
                    manifest['configuration_selection'],manifest['command_assignments'],
                    fast_display=True,metadata_targets=targets)
                require(m['files']==manifest['files'],'source snapshot differs during replay')
                assert_replay(preview,read_project_json(staging/'phase1_export.json'))
                require(verify_job(job)==manifest,'parent analysis changed during replay')
                _verified_inputs(job,manifest)
                _verify_retained_preview(job,manifest)
                write_new(staging/'materialization_link.json',{'parent_report':manifest['report_sha256'],
                    'targets':[list(t) for t in targets],'key':key})
                staging.rename(dest)
            except BaseException:
                shutil.rmtree(staging,ignore_errors=True)
                raise
        link=read_json(dest/'materialization_link.json')
        require(link=={'parent_report':manifest['report_sha256'],'targets':[list(t) for t in targets],'key':key},'materialization identity mismatch')
        m=verify_job(dest)
        if 'retained_dependencies_sha256' in m:
            from .retained_worker import verify_dependency_evidence
            verify_dependency_evidence(dest, job, m['retained_dependencies_sha256'])
        require(m.get('metadata_stage')=='SELECTIVE_MATERIALIZATION' and m['files']==manifest['files'],'materialization source identity mismatch')
        assert_replay(preview,read_project_json(dest/'phase1_export.json'))
        require(verify_job(job)==manifest,'parent analysis changed during materialization')
        _verify_retained_preview(job,manifest)
        return dest/'phase1_export.json'


def materialize_selection(job, mode, threshold, upper_threshold, *, function_ids=None, _builder=None):
    manifest=verify_job(job)
    path=job/'phase1_export.json'
    if manifest.get('metadata_stage')!=PREVIEW:return path
    s=build_selection_from_path(path,mode=mode,threshold=threshold,upper_threshold=upper_threshold)
    s=filter_selection_by_function_ids(s,function_ids)
    # Enrich every identifiable selected function, including warning-marked
    # functions. A warning cannot establish that metadata will be unavailable.
    # Do not invent an identity for malformed rows; retain them for diagnostics.
    rows=[r['phase1_function'] for r in s['rows'] if r['selection']=='selected'
          and all(isinstance(r['phase1_function'].get(k),str) and r['phase1_function'][k].strip()
                  for k in ('file','language','signature'))]
    return materialize(job,targets_for(rows),_builder=_builder) if rows else path


def inspect_function(job, row_index, *, _builder=None):
    path=job/'phase1_export.json';verify_job(job)
    report=read_project_json(path)
    require(type(row_index) is int and 0<=row_index<len(report['functions']),'invalid inspection row')
    path=materialize(job,targets_for([report['functions'][row_index]]),_builder=_builder)
    return read_project_json(path)['functions'][row_index]


def preview_readiness(report, mode, threshold=None, upper_threshold=None):
    """Pure, fast UI readiness; no file reads, model probe, RAG or Clang calls."""
    from phase2.common import canonical
    sel=build_selection(canonical(report),mode=mode,threshold=threshold,upper_threshold=upper_threshold)
    deferred=report.get('details',{}).get('metadata_stage')==PREVIEW
    items=[]
    for row in sel['rows']:
        if row['selection']!='selected':continue
        f=row['phase1_function'];reasons=list(row['reasons'])
        hard=[r for r in reasons if r in ('CCN_UNKNOWN','FUNCTION_ID_MISSING','UNSUPPORTED_FUNCTION_ORIGIN_OR_LANGUAGE','MISSING_FILE','MISSING_SIGNATURE','MISSING_CONFIGURATION','CONFIGURATION_METADATA_INVALID','CONFIGURATION_SNAPSHOT_REVIEW_REQUIRED')]
        state='SOURCE_FACTS_READY_FOR_PREFLIGHT' if not reasons else 'BLOCKED'
        if deferred and not hard:state='SEMANTIC_ENRICHMENT_REQUIRED'
        items.append({'function':f.get('function'), 'file':f.get('file'),'ccn':row['ccn'],'state':state,
                      'reasons':[r for r in reasons if r=='ANALYSIS_REVIEW_REQUIRED'] if state=='SEMANTIC_ENRICHMENT_REQUIRED' else reasons,
                      'warnings':f.get('warnings',[])})
    return {'rows':items,'counts':dict(Counter(r['state'] for r in items))}
