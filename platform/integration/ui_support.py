"""Testable UI helpers. No Streamlit import, no network, no model inference."""
from pathlib import Path
import json
from .paths import verify_job
from phase2.cli import load_config
from phase2.common import identity, read_json, require, write_new
from phase2.coverage_intent import normalize_criteria, LABELS
from phase2.store import verify_export


def active_job(base, job_id):
    """Never auto-select or enumerate previous jobs. Session must name a job."""
    if not job_id:
        return None
    require(isinstance(job_id,str) and len(job_id)==32 and all(c in '0123456789abcdef' for c in job_id), 'invalid active job ID')
    job=base/job_id
    require(job.is_dir() and (job/'analysis_manifest.json').is_file(), 'active analysis unavailable; upload and analyze again')
    return job


def coverage_config(job, config, criteria):
    """Immutable per-job derived configuration; original operator file untouched."""
    cfg=load_config(config)
    cfg['coverage_criteria']=normalize_criteria(criteria)
    require('mcdc' not in cfg['coverage_criteria'] or cfg['max_cases']>=2, 'MC/DC needs at least two cases per generation batch')
    path=job/'ui_configs'/(identity(cfg)+'.json')
    if path.exists():
        require(read_json(path)==cfg,'derived configuration changed')
    else:
        write_new(path,cfg)
    return path


def case_records(run):
    """Human readable candidates, excluding superseded predictions from the copy view.
    Original proposals and detailed evidence stay in authoritative JSON.
    """
    verify_export(run)
    records=[]
    for r in run['results']:
        if r.get('selection')!='selected': continue
        f=r.get('source_snapshot',{}).get('function',{})
        for c in r.get('cases',[]):
            if c.get('superseded_by'): continue
            case=c['case']
            records.append({'function':f.get('signature') or r.get('function_id'),
                'file':f.get('file',''), 'ccn':r.get('ccn'), 'case_id':c['case_id'],
                'title':case['title'],'setup':case['setup'],'calls':case['calls'],
                'expected':case['expected'],'target_ids':case['target_ids'],
                'evidence_ids':case['evidence_ids'],'oracle_class':case['oracle_class'],
                'expectation_status':c['expectation_check']['status'],
                'review':c.get('semantic_review','PENDING'),'questions':case['questions']})
    return records


def copy_text(run, records=None):
    records=case_records(run) if records is None else records
    criteria=run['snapshot'].get('coverage_criteria',[])
    lines=['UNIT TEST CASES — CANDIDATES FOR REVIEW',
           'Coverage requested: '+(', '.join(LABELS[x] for x in criteria) if criteria else 'Legacy default'),
           'Execution and coverage: NOT MEASURED (Phase 3).',
           'Expectations without independent evidence are not verified. Superseded proposals remain in the audit JSON.', '']
    def show(value): return json.dumps(value,ensure_ascii=False,indent=2)
    for n,r in enumerate(records,1):
        lines.extend([f"{n}. {r['title']}",f"Function: {r['function']} | File: {r['file']} | CCN: {r['ccn']}",
                      f"Case ID: {r['case_id']}",f"Setup: {show(r['setup'])}",f"Calls: {show(r['calls'])}",
                      f"Expected: {show(r['expected'])}",f"Oracle: {r['oracle_class']} / {r['expectation_status']}",
                      f"Review: {r['review']}",f"Targets: {show(r['target_ids'])}",f"Evidence: {show(r['evidence_ids'])}",
                      f"Open questions: {show(r['questions'])}",''])
    lines.append('FUNCTION PROCESSING STATUS (selected only)')
    for r in run['results']:
        if r.get('selection')=='selected':
            lines.append(f"{r.get('function_id')}: {r['status']} | reasons={show(r.get('reasons',[]))} | unresolved={show(r.get('unresolved',[]))} | unplanned={show(r.get('target_accounting',{}).get('not_planned',[]))}")
    return '\n'.join(lines)+'\n'


def complexity_bounds(report):
    """Use observed valid CCN; unknown values are not treated as zero."""
    values=[f['ccn'] for f in report['functions'] if type(f.get('ccn')) is int and f['ccn']>=1]
    return (min(values),max(values)) if values else None


def preview_selection(report, mode, lower=None, upper=None):
    """Display-only scope preview. The worker independently validates the immutable export."""
    require(mode in {'all','range'}, 'invalid UI selection mode')
    if mode=='range':
        bounds=complexity_bounds(report)
        require(bounds is not None and type(lower) is int and type(upper) is int and bounds[0]<=lower<=upper<=bounds[1], 'range outside observed complexity bounds')
    else:
        require(lower is None and upper is None,'all does not take bounds')
    selected=[]; unknown=0
    for index,f in enumerate(report['functions']):
        n=f.get('ccn'); known=type(n) is int and n>=1
        if not known: unknown+=1
        if mode=='all' or (known and lower<=n<=upper): selected.append((index,f))
    selected.sort(key=lambda pair:(pair[1].get('ccn') is None,-(pair[1].get('ccn') or 0),pair[0]))
    return {'selected':selected,'unknown':unknown,'total':len(report['functions'])}


def folder_archive(files, destination):
    """Pack browser-selected directory members into one uncompressed ZIP; keep relative paths.
    Frozen Phase 1 independently enforces its own ZIP limits and extraction rules.
    Reject ambiguous names instead of silently flattening folder structure.
    """
    import unicodedata, zipfile, os
    from pathlib import PurePosixPath
    limit=min(200,int(os.environ.get('UTP_MAX_UPLOAD_MB','200')))*1024*1024
    file_limit=min(5,int(os.environ.get('UTP_MAX_SOURCE_FILE_MB','5')))*1024*1024
    allowed={'.c','.h','.cpp','.cc','.cxx','.hpp','.hh','.hxx','.json'}
    members=[];seen=set();total=0
    require(0<len(files)<=min(20000,int(os.environ.get('UTP_MAX_ZIP_MEMBERS','20000'))),'folder member limit exceeded')
    for f in files:
        name=f.name.replace('\\','/');p=PurePosixPath(name)
        require(bool(name) and not p.is_absolute() and '\x00' not in name and ':' not in name and all(x not in ('','.','..') for x in name.split('/')), 'unsafe folder path')
        require(p.suffix.lower() in allowed,'unsupported folder member')
        if p.suffix.lower()=='.json' and p.name!='compile_commands.json': continue
        key=tuple(unicodedata.normalize('NFC',x).casefold() for x in p.parts)
        require(key not in seen,'duplicate folder path; upload a ZIP if the browser did not preserve relative paths')
        seen.add(key);data=f.getbuffer() if hasattr(f,'getbuffer') else f.getvalue()
        require(len(data)<=file_limit,'folder member exceeds source limit');total+=len(data)+len(name.encode())*2+128
        require(total<=limit,'folder exceeds upload limit; use a smaller source project')
        members.append((name,f))
    require(bool(members),'folder contains no supported source or compile database')
    require(not destination.exists(),'folder archive exists')
    with zipfile.ZipFile(destination,'x',compression=zipfile.ZIP_STORED) as z:
        for name,f in members: z.writestr(name,f.getvalue())
    require(destination.stat().st_size<=limit,'folder ZIP exceeds upload limit')
    return destination
