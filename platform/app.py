"""Sequential tester UI: upload → analysis → coverage-directed generation → export.
The preserved Phase 1 counting algorithm and Phase 2 validation/security boundaries are retained.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import perf_counter

import streamlit as st
from integration.paths import ROOT, create_job, save_new_bytes, verify_job
from integration.knowledge_admin import initialize
from integration.ui_support import active_job, coverage_config, case_records, copy_text, complexity_bounds, preview_selection, folder_archive
from phase2.common import read_json, require, loads, write_new
from phase2.coverage_intent import CRITERIA, LABELS, normalize_criteria
from phase2.review import review_package
from phase2.store import verify_export
from integration.progressive import preview_readiness, PREVIEW, inspect_function
from integration.retained_worker import WorkerClient, WorkerUnavailable

os.umask(0o077)
st.set_page_config(page_title='AI Software Testing Platform',layout='wide')
st.title('AI Software Testing Platform')
st.caption('C/C++ • Local source analysis and unit test-case generation · v0.4.6 validation candidate')
RUNS=ROOT/'runs'; RUNS.mkdir(mode=0o700,exist_ok=True)


def child(arguments, timeout):
    env=os.environ.copy(); env.update(PYTHONDONTWRITEBYTECODE='1',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
    p=subprocess.run([sys.executable,'-m','integration',*map(str,arguments)],cwd=ROOT,env=env,capture_output=True,text=True,timeout=timeout)
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout)[-2000:])
    return p.stdout


def safe_ui(fn):
    try: return fn()
    except (OSError,ValueError,KeyError,TypeError,RuntimeError,subprocess.TimeoutExpired) as exc:
        st.error(f'{type(exc).__name__}: {str(exc)[:1800]}')
        return None


def clear_analysis():
    # Do not delete evidence or files from disk. Hide stale results immediately.
    worker=st.session_state.pop('retained_worker',None)
    if worker is not None:worker.close()
    st.session_state.pop('retained_status',None)
    st.session_state.pop('active_analysis',None)
    st.session_state.pop('active_generation',None)
    st.session_state.pop('analysis_view',None)
    st.session_state.pop('inspected_functions',None)


def new_analysis():
    st.subheader('1. Upload source code')
    # No model, RAG or technical configuration on the initial page.
    upload_mode=st.radio('Source input',['Files or ZIP','Folder'],horizontal=True,key='upload_mode',on_change=clear_analysis)
    files=st.file_uploader('Choose source code',type=['zip','c','h','cpp','cc','cxx','hpp','hh','hxx','json'] if upload_mode=='Files or ZIP' else ['c','h','cpp','cc','cxx','hpp','hh','hxx','json'],
                           accept_multiple_files=True if upload_mode=='Files or ZIP' else 'directory',key='source_upload_'+upload_mode,on_change=clear_analysis,
                           help='Include compile_commands.json when available. Source files are analyzed statically, never executed.')
    if not files: return
    project=''; languages=['C','C++']; flags=''; paths=''; policy=None
    with st.expander('Build configuration (optional)'):
        st.caption('Use authentic compiler configuration for definitive complexity. Missing headers/macros can change the result. For nested folders, use a ZIP if your browser does not preserve relative paths.')
        project=st.text_input('Project name (optional)',key='source_project',on_change=clear_analysis)
        languages=st.multiselect('Languages',['C','C++'],default=['C','C++'],key='source_languages',on_change=clear_analysis)
        flags=st.text_input('Build flags',placeholder='-Iinclude -std=c11',key='source_flags',on_change=clear_analysis)
        paths=st.text_area('Analyze only these exact source paths (one per line; blank = all)',key='source_paths',on_change=clear_analysis)
        policy=st.file_uploader('Optional build policy JSON',type=['json'],key='source_policy',on_change=clear_analysis)
    st.caption('Analyze stores a private source snapshot on this computer. Upload only authorized source files.')
    if not st.button('Analyze',type='primary',disabled=not files): return
    clear_analysis()
    def work():
        require(bool(files) and bool(languages),'select source files and at least one language')
        begin=perf_counter(); job=create_job(RUNS)
        default_name=(Path(files[0].name).stem if len(files)==1 else 'Uploaded project') if upload_mode!='Folder' else 'Uploaded folder'
        name=project.strip() or default_name
        with tempfile.TemporaryDirectory(prefix='uploads-',dir=job) as td:
            input_paths=[]
            if upload_mode=='Folder':
                input_paths=[folder_archive(files,Path(td)/'folder.zip')]
            else:
                for i,f in enumerate(files):
                    basename=Path(f.name.replace('\\','/')).name
                    require(basename not in {'','.','..'},'invalid upload filename')
                    dest=Path(td)/str(i)/basename; save_new_bytes(dest,f.getvalue()); input_paths.append(dest)
            args=['analyze',job,*input_paths,'--project',name,'--report-threshold',1,'--fast-display','--progressive','--flags='+flags]
            for lang in languages: args+=['--language',lang]
            for path in paths.splitlines():
                if path.strip(): args+=['--file',path.strip()]
            if policy:
                bp=Path(td)/'build_policy.json';save_new_bytes(bp,policy.getvalue());args+=['--build-policy',bp]
            with st.spinner('Analyzing source files locally…'):
                if os.environ.get('AI_TESTING_RETAINED_WORKER')=='1':
                    build_policy=read_json(bp) if policy else {}
                    require(set(build_policy)<={'configuration_selection','command_assignments'},'unknown build policy key')
                    request={'job':str(job),'inputs':list(map(str,input_paths)),'project':name,'languages':languages,
                        'flags':flags,'paths':[p.strip() for p in paths.splitlines() if p.strip()] or None,**build_policy}
                    worker,status=WorkerClient.start(request)
                    if status['status']=='BUSY':child(args,900)
                    if worker is not None:st.session_state['retained_worker']=worker
                    st.session_state['retained_status']=status
                else:child(args,900)
        manifest=verify_job(job)
        report=read_json(job/'phase1_export.json')
        st.session_state['analysis_view']=(job.name,report,manifest,perf_counter()-begin)
        st.session_state['active_analysis']=job.name
    safe_ui(work)


def retained_request(command):
    worker=st.session_state.get('retained_worker')
    if worker is None:
        require(not st.session_state.get('retained_status',{}).get('blocked'),'Retained source validation failed; Analyze again before continuing.')
        return False
    try:
        answer=worker.call(command)
        require(answer.get('status')=='OK','unexpected retained worker response')
        return True
    except WorkerUnavailable:
        st.session_state.pop('retained_worker',None)
        st.session_state['retained_status']={'retained':False,'reason':'Worker expired or unavailable; verified replay.'}
        return False
    except (ValueError,RuntimeError):
        st.session_state.pop('retained_worker',None);worker.close()
        st.session_state['retained_status']={'retained':False,'blocked':True,'reason':'Retained source validation failed; Analyze again.'}
        raise


def download(path,label,key):
    if path.is_file(): st.download_button(label,path.read_bytes(),file_name=path.name,key=key)


def render_analysis(job):
    view=st.session_state.get('analysis_view')
    require(view is not None and view[0]==job.name,'analysis view unavailable; analyze again')
    _,report,manifest,elapsed=view
    st.divider(); st.subheader('2. Cyclomatic complexity')
    st.caption(f"Project: {report['project_name']}")
    s=report['summary']; cols=st.columns(4)
    cols[0].metric('Functions',s['functions_total']);cols[1].metric('Files analyzed',report['files_analyzed']);cols[2].metric('Files failed',report['files_failed']);cols[3].metric('Analysis wall time',f'{elapsed:.3f} s')
    if report.get('errors') or report.get('skipped') or report['files_failed'] or any(f.get('warnings') or f.get('analysis_status')!='Successful' for f in report['functions']):
        st.warning('Analysis has scope limitations or warnings. Inspect details and resolve missing headers/build configuration before treating results as definitive.')
    functions=report['functions']
    if manifest.get('metadata_stage')==PREVIEW:
        st.caption('Fast complexity preview. Semantic metadata is collected on inspection or for the selected generation scope.')
    status=st.session_state.get('retained_status')
    if status:
        st.caption('Retained compiler worker active (experimental, expires when idle).' if status.get('retained') else 'Verified replay mode: '+status.get('reason',status.get('status','unavailable')))
    table=[{'Function':f.get('function'),'Cyclomatic complexity':f.get('ccn'),'File':f.get('file'),'Configuration':f.get('configuration'),'Status':f.get('analysis_status')} for f in functions]
    if functions:
        event=st.dataframe(table,hide_index=True,use_container_width=True,on_select='rerun',selection_mode='single-row',key=f'function_table_{job.name}')
        rows=event.selection.rows
        if rows and 0<=rows[0]<len(functions):
            idx=rows[0]; f=functions[idx]
            if manifest.get('metadata_stage')==PREVIEW:
                cache=st.session_state.setdefault('inspected_functions',{})
                if idx not in cache:
                    def inspect():
                        import uuid
                        out=job/'inspections'/f'{uuid.uuid4().hex}.json'
                        with st.spinner('Collecting selected function metadata…'):
                            if retained_request({'op':'inspect','row':idx}):return inspect_function(job,idx)
                            child(['inspect-function',job,'--row',idx,'--output',out],900)
                        return read_json(out)
                    result=safe_ui(inspect)
                    if result is not None:cache[idx]=result
                if idx in cache:f=cache[idx]
            st.markdown('#### Function inspector')
            st.write(f"{f.get('signature') or f.get('function')} · CCN {f.get('ccn')} · {f.get('file')}")
            source=f.get('source_metadata') or {}
            if source.get('source_body'):st.code(source['source_body'],language='cpp' if f.get('language')=='C++' else 'c')
            else:st.info('Function body unavailable; review analysis status.')
            # Only materialize the chosen function's detailed metadata, not every row.
            with st.expander('Parameters, return type, branches, calls, variables, types and configuration'):
                st.json({k:v for k,v in f.items() if k!='source_metadata'},expanded=False)
                st.json({k:v for k,v in source.items() if k!='source_body'},expanded=False)
        else:st.caption('Click a row to inspect its source and metadata.')
    else:st.info('No functions detected.')
    with st.expander('Analysis diagnostics and timings'):
        st.write({'wall_time_s':round(elapsed,6),'phase1_reported_analysis_s':report.get('duration_s'),'adapter_timings_s':manifest.get('timings_s',{})})
        if st.checkbox('Show full diagnostics',key=f'diag_{job.name}'):
            st.json({k:report.get(k) for k in ('notes','errors','skipped','file_results')},expanded=False)
    if st.checkbox('Show source facts download',key=f'facts_{job.name}'):
        safe_ui(lambda: (verify_job(job),download(job/'phase1_export.json','Download complexity preview (JSON)' if manifest.get('metadata_stage')==PREVIEW else 'Download source facts (JSON)',f'factsdl_{job.name}')))
    return report


def render_generation(job,report):
    st.divider(); st.subheader('3. Select functions and coverage')
    if not report['functions']:
        st.warning('No functions discovered. Check the analysis details before continuing.');return
    bounds=complexity_bounds(report)
    st.caption(f'Observed numerical complexity: {bounds[0]} – {bounds[1]} (unavailable values excluded)' if bounds else 'No known complexity values')
    mode=st.radio('Functions to test',['all','range'],index=0,format_func={'all':'All functions','range':'Select complexity range'}.get,horizontal=True,key=f'mode_{job.name}')
    threshold=upper=None
    if mode=='range':
        if bounds is None:st.warning('No known complexity values. Use All to review unavailable rows.');return
        lo,hi=bounds
        a,b=st.columns(2)
        if lo==hi:
            a.metric('From (inclusive)',lo);b.metric('To (inclusive)',hi);threshold=upper=lo
        else:
            threshold=int(a.number_input('From (inclusive)',min_value=lo,max_value=hi,value=lo,step=1,key=f'lo_{job.name}'))
            upper=int(b.number_input('To (inclusive)',min_value=lo,max_value=hi,value=hi,step=1,key=f'hi_{job.name}'))
        if upper<threshold:st.error('From must be less than or equal to To.');return
    preview=preview_selection(report,mode,threshold,upper)
    count=len(preview['selected'])
    st.write(f'**{count} of {preview["total"]}** functions selected. Highest complexity processed first.')
    if preview['unknown']:st.warning(f'{preview["unknown"]} functions have unavailable complexity. They are review items, never assigned an invented CCN.')
    readiness_preview=preview_readiness(report,mode,threshold,upper)
    counts=readiness_preview['counts']
    potential=counts.get('SEMANTIC_ENRICHMENT_REQUIRED',0)+counts.get('SOURCE_FACTS_READY_FOR_PREFLIGHT',0)
    blocked=counts.get('BLOCKED',0)
    st.write(f'{potential} potentially eligible · {blocked} blocked by source/metadata checks')
    if counts.get('SEMANTIC_ENRICHMENT_REQUIRED'):
        st.caption('Potentially eligible functions require compiler metadata enrichment and full preflight before model dispatch.')
    if blocked:
        with st.expander('Why selected functions are blocked'):
            st.dataframe([{'Function':r['function'],'File':r['file'],'CCN':r['ccn'],'Reason':'; '.join(r['reasons']),'Compiler warnings':'; '.join(r['warnings'])} for r in readiness_preview['rows'] if r['state']=='BLOCKED'],hide_index=True)
    if not potential:
        st.error('No selected functions have reliable source facts. Upload the complete project including headers, generated configuration and authentic compiler flags.')
    criteria=[k for k in CRITERIA if st.checkbox(LABELS[k],value=(k=='branch'),key=f'cov_{k}_{job.name}')]
    st.caption('Coverage criteria guide test design. Actual coverage is measured only during Phase 3.')
    default_root=ROOT/'knowledge_base'/'projects'/job.name
    with st.expander('Local model and approved RAG settings'):
        kn=Path(st.text_input('Approved knowledge directory',os.environ.get('AI_TESTING_KNOWLEDGE_ROOT',str(default_root)),key=f'kn_{job.name}')).expanduser()
        cfg=Path(st.text_input('Model/retrieval configuration JSON',os.environ.get('AI_TESTING_MODEL_CONFIG',str(kn/'config.json')),key=f'cfg_{job.name}')).expanduser()
        if st.button('Create empty knowledge templates',key=f'init_{job.name}',disabled=kn.exists()):
            safe_ui(lambda:initialize(kn,report['project_name']))
        exploratory=st.checkbox('Allow exploratory candidates with incomplete evidence (not production-ready)',key=f'expl_{job.name}')
        trial=st.text_input('Trial ID', 'trial-001',key=f'trial_{job.name}',help='Change only to request a separate generation experiment.')
        st.caption('Use the locally configured Qwen server and approved knowledge for this project. Empty templates do not approve or ingest any documents.')
    configured=kn.is_dir() and cfg.is_file()
    if not configured:
        st.warning('Set the approved knowledge directory and local model configuration in the settings above before generation.')
    if not criteria: st.warning('Choose at least one coverage criterion.')
    signature=(job.name,mode,threshold,upper,tuple(criteria),str(kn),str(cfg),exploratory,trial)
    if st.button('Generate unit test cases',type='primary',disabled=not configured or not criteria or not potential,key=f'generate_{job.name}'):
        st.session_state.pop('active_generation',None)
        def work():
            derived=coverage_config(job,cfg,criteria)
            import uuid
            ready_path=job/'preflight_attempts'/f'{uuid.uuid4().hex}.json'
            args=['generate',job,'--knowledge',kn,'--config',derived,'--mode',mode,'--resume','--trial',trial,'--readiness-output',ready_path]
            if threshold is not None: args+=['--threshold',threshold,'--upper-threshold',upper]
            if exploratory: args+=['--exploratory']
            try:
                with st.spinner('Enriching selected source metadata and generating test cases with local Qwen and approved knowledge. Completed functions are checkpointed…'):
                    retained_request({'op':'materialize','mode':mode,'threshold':threshold,'upper_threshold':upper})
                    output=loads(child(args,14400))
            finally:
                if ready_path.is_file():
                    actual=read_json(ready_path)
                    st.write({'Actual preflight states':actual['state_counts'],'Blockers':actual['blockers']})
                    with st.expander('Actual per-function preflight evidence'):
                        st.json(actual['rows'],expanded=False)
            path=Path(output['result_directory']).resolve()/'run.json'
            require(path.is_relative_to((job/'generations').resolve()),'unexpected generation directory')
            run=read_json(path); verify_export(run)
            require(run['snapshot'].get('coverage_criteria')==normalize_criteria(criteria),'coverage configuration mismatch')
            st.session_state['active_generation']=(signature,str(path))
        safe_ui(work)
    result=st.session_state.get('active_generation')
    if result and result[0]==signature:
        safe_ui(lambda:render_results(Path(result[1]),job))


def render_results(path,job):
    run=read_json(path); verify_export(run)
    st.divider();st.subheader('4. Generated unit test cases')
    records=sorted(case_records(run),key=lambda r:(r.get('ccn') is None,-(r.get('ccn') or 0)))
    selected=[r for r in run['results'] if r.get('selection')=='selected']
    st.caption('Coverage requested: '+', '.join(LABELS[x] for x in run['snapshot']['coverage_criteria'])+' · Execution coverage not measured')
    cols=st.columns(3);cols[0].metric('Selected functions',len(selected));cols[1].metric('Candidates',len(records));cols[2].metric('Oracle-verified expectations',sum(c['expectation_status']=='EXPECTATION_VERIFIED' for c in records))
    if not records: st.warning('No candidates generated. Inspect the function status and unresolved gaps below.')
    else:
        st.dataframe([{'Function':r['function'],'Test case':r['title'],'Setup':json.dumps(r['setup'],ensure_ascii=False),'Inputs':json.dumps(r['calls'],ensure_ascii=False),'Expected':json.dumps(r['expected'],ensure_ascii=False),'Expectation status':r['expectation_status']} for r in records],hide_index=True,use_container_width=True)
    text=copy_text(run,records)
    with st.expander('Copy all generated test cases'):
        st.caption('Use the copy icon in the text box to copy the candidate test cases and their status.')
        st.code(text,language='text')
    st.download_button('Download test cases (TXT)',text,file_name='test_cases.txt',mime='text/plain',key=f'txt_{job.name}')
    for name,label in [('test_cases.xlsx','Download Excel'),('test_cases.csv','Download CSV'),('run.json','Download JSON (full evidence)')]:
        download(path.parent/name,label,f'p2_{job.name}_{name}')
    st.caption('Excel/CSV/JSON retain the audit history, including superseded predictions. These are candidates, not executed or approved tests.')
    with st.expander('Function status, validation and unresolved coverage targets'):
        st.dataframe([{'Function':r['function_id'],'Status':r['status'],'Unplanned targets':len(r.get('target_accounting',{}).get('not_planned',[])),'Open issues':len(r.get('unresolved',[]))} for r in selected],hide_index=True)
        st.json([{'function_id':r['function_id'],'reasons':r.get('reasons',[]),'unresolved':r.get('unresolved',[]),'target_accounting':r.get('target_accounting',{}),'coverage_design':r.get('coverage_design',{})} for r in selected],expanded=False)
    with st.expander('Authorized review / Phase 3 handoff'):
        download(path.parent/'review_template.json','Download review template',f'review_template_{job.name}')
        review=st.file_uploader('Upload completed authorized review JSON',type=['json'],key=f'review_{path}')
        if review and st.button('Validate handoff',key=f'handoff_{path}'):
            def handoff():
                value=review_package(run,loads(review.getvalue()))
                out=path.parent/f'handoff_{__import__("uuid").uuid4().hex}.json';write_new(out,value)
                st.json({'status':value['status'],'approved_cases':len(value['approved_cases']),'function_gaps':value['function_gaps']})
                download(out,'Download reviewed handoff',f'handoff_dl_{job.name}')
            safe_ui(handoff)

new_analysis()
job=safe_ui(lambda:active_job(RUNS,st.session_state.get('active_analysis')))
if job is not None:
    report=safe_ui(lambda:render_analysis(job))
    if report is not None: safe_ui(lambda:render_generation(job,report))
