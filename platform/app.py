"""Minimal four-step tester UI. Compiler facts and local model validation stay intact."""
from __future__ import annotations
import json, os, subprocess, sys, tempfile, time, uuid
from pathlib import Path
from time import perf_counter
import streamlit as st
from integration.paths import ROOT, create_job, save_new_bytes, verify_job
from integration.ui_support import active_job, case_records, copy_text, complexity_bounds, preview_selection
from integration.simple_frontend import upload_profile, generation_settings, live_progress, preview_csv, excel_sheets, preview_excel, function_failures
from phase2.common import read_json, read_project_json, require, loads
from phase2.coverage_intent import CRITERIA, LABELS, normalize_criteria
from phase2.store import verify_export
from integration.progressive import PREVIEW, inspect_function
from integration.retained_worker import WorkerClient, WorkerUnavailable

os.umask(0o077)
st.set_page_config(page_title='AI Software Testing Platform',layout='wide')
st.title('AI Software Testing Platform')
st.caption('C/C++ source analysis and AI-assisted unit test design')
RUNS=ROOT/'runs';RUNS.mkdir(mode=0o700,exist_ok=True)

def child(arguments,timeout,progress=None):
    env=os.environ.copy();env.update(PYTHONDONTWRITEBYTECODE='1',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
    command=[sys.executable,'-m','integration',*map(str,arguments)]
    if progress is None:
        p=subprocess.run(command,cwd=ROOT,env=env,capture_output=True,text=True,timeout=timeout)
        if p.returncode:raise RuntimeError((p.stderr or p.stdout)[-2000:])
        return p.stdout
    # File-backed stdout/stderr avoids pipe deadlocks while monitoring committed events.
    with tempfile.TemporaryFile(mode='w+t') as out,tempfile.TemporaryFile(mode='w+t') as err:
        with subprocess.Popen(command,cwd=ROOT,env=env,stdout=out,stderr=err,text=True) as p:
            start=perf_counter()
            try:
                while p.poll() is None:
                    progress()
                    if perf_counter()-start>timeout:
                        raise subprocess.TimeoutExpired(command,timeout)
                    time.sleep(1)
            finally:
                if p.poll() is None:
                    p.terminate()
                    try:p.wait(timeout=10)
                    except subprocess.TimeoutExpired:p.kill();p.wait()
            progress();out.seek(0);err.seek(0)
            stdout=out.read()
            if p.returncode:raise RuntimeError((err.read() or stdout)[-2000:])
            return stdout

def safe_ui(fn):
    try:return fn()
    except (OSError,ValueError,KeyError,TypeError,RuntimeError,subprocess.TimeoutExpired) as exc:
        st.error(f'{str(exc)[:1800]}')
        return None

def clear_analysis():
    worker=st.session_state.pop('retained_worker',None)
    if worker is not None:worker.close()
    for key in ('retained_status','active_analysis','active_generation','analysis_view','inspected_functions','profile','trials'):
        st.session_state.pop(key,None)

def new_analysis():
    st.subheader('1. Upload source code')
    files=st.file_uploader('Choose C/C++ files or ZIP',type=['zip','c','h','cpp','cc','cxx','hpp','hh','hxx','json'],
                           accept_multiple_files=True,key='source_upload_simple',on_change=clear_analysis,
                           help='For a complete project or nested folders, upload a ZIP including headers and its compilation database if available.')
    if not files:return
    if not st.button('Analyze',type='primary'):return
    clear_analysis()
    def work():
        profile=upload_profile(files,ROOT)
        begin=perf_counter();job=create_job(RUNS)
        with tempfile.TemporaryDirectory(prefix='uploads-',dir=job) as td:
            paths=[]
            for i,f in enumerate(files):
                basename=Path(f.name.replace('\\','/')).name
                require(basename not in {'','.','..'},'invalid upload filename')
                dest=Path(td)/str(i)/basename;save_new_bytes(dest,f.getvalue());paths.append(dest)
            args=['analyze',job,*paths,'--project',profile['project'],'--report-threshold',1,'--fast-display','--progressive','--flags='+profile['flags']]
            for language in profile['languages']:args+=['--language',language]
            with st.spinner('Analyzing source files…'):
                if os.environ.get('AI_TESTING_RETAINED_WORKER')=='1':
                    request={'job':str(job),'inputs':list(map(str,paths)),'project':profile['project'],
                             'languages':profile['languages'],'flags':profile['flags'],'paths':None}
                    worker,status=WorkerClient.start(request)
                    if status['status']=='BUSY':child(args,900)
                    if worker is not None:st.session_state['retained_worker']=worker
                    st.session_state['retained_status']=status
                else:child(args,900)
        manifest=verify_job(job);report=read_project_json(job/'phase1_export.json')
        st.session_state['analysis_view']=(job.name,report,manifest,perf_counter()-begin)
        st.session_state['profile']=profile
        st.session_state['active_analysis']=job.name
    safe_ui(work)

def retained_request(command):
    worker=st.session_state.get('retained_worker')
    if worker is None:
        require(not st.session_state.get('retained_status',{}).get('blocked'),'Source validation failed. Analyze again before continuing.')
        return False
    try:
        answer=worker.call(command);require(answer.get('status')=='OK','unexpected retained worker response')
        return True
    except WorkerUnavailable:
        st.session_state.pop('retained_worker',None);st.session_state['retained_status']={'retained':False}
        return False
    except (ValueError,RuntimeError):
        st.session_state.pop('retained_worker',None);worker.close()
        st.session_state['retained_status']={'retained':False,'blocked':True}
        raise

def render_analysis(job):
    view=st.session_state.get('analysis_view')
    require(view is not None and view[0]==job.name,'analysis unavailable; analyze again')
    _,report,manifest,elapsed=view
    st.divider();st.subheader('2. Analysis results')
    if st.session_state['profile'].get('reference'):st.caption('Bundled reference example — synthetic requirements, not client evidence.')
    cols=st.columns(3)
    cols[0].metric('Functions',report['summary']['functions_total'])
    cols[1].metric('Files analyzed',report['files_analyzed'])
    cols[2].metric('Analysis time',f'{elapsed:.1f} s')
    scope_path=job/'build_scope_report.json'
    if scope_path.is_file():
        scope=read_json(scope_path)
        cpp_info=scope.get('project_cpp_definitions',{})
        hdr_info=scope.get('first_party_header_definitions',{})
        dep_info=scope.get('dependency_only_headers',{})
        sc=st.columns(3)
        sc[0].metric('Project .cpp definitions',f"{cpp_info.get('total',0)} ({cpp_info.get('in_real_build_context_count',0)} in build)")
        sc[1].metric('First-party header definitions',f"{hdr_info.get('analyzed_in_real_build_context_count',0)} in build / {hdr_info.get('outside_analyzed_scope_count',0)} outside")
        sc[2].metric('Dependency-only headers',f"{dep_info.get('total_files',0)} staged ({dep_info.get('excluded_from_selected_scope_count',0)} excluded)")
        with st.expander('Build-aware scope report'):
            st.json(scope,expanded=False)
    functions=report['functions']
    if report.get('errors') or report.get('skipped') or report['files_failed'] or any(f.get('warnings') or f.get('analysis_status')!='Successful' for f in functions):
        st.warning('Some source facts require review. All matching functions will be accounted for; missing facts are never invented.')
    table=[{'Function':f.get('function'),'Complexity':f.get('ccn'),'File':f.get('file'),'Configuration':f.get('configuration'),'Status':f.get('analysis_status')} for f in functions]
    if functions:
        event=st.dataframe(table,hide_index=True,use_container_width=True,on_select='rerun',selection_mode='single-row',key=f'table_{job.name}')
        rows=event.selection.rows
        if rows and 0<=rows[0]<len(functions):
            idx=rows[0];f=functions[idx]
            if manifest.get('metadata_stage')==PREVIEW:
                cache=st.session_state.setdefault('inspected_functions',{})
                if idx not in cache:
                    def inspect():
                        out=job/'inspections'/f'{uuid.uuid4().hex}.json'
                        with st.spinner('Inspecting function…'):
                            if retained_request({'op':'inspect','row':idx}):return inspect_function(job,idx)
                            child(['inspect-function',job,'--row',idx,'--output',out],900)
                        return read_json(out)
                    result=safe_ui(inspect)
                    if result is not None:cache[idx]=result
                if idx in cache:f=cache[idx]
            with st.expander('Selected function details'):
                st.write(f.get('signature') or f.get('function'))
                source=f.get('source_metadata') or {}
                if source.get('source_body'):st.code(source['source_body'],language='cpp' if f.get('language')=='C++' else 'c')
                else:st.info('Source body unavailable.')
                st.json({k:v for k,v in f.items() if k!='source_metadata'},expanded=False)
    else:st.info('No functions detected.')
    return report

def render_generation(job,report):
    st.divider();st.subheader('3. Generate test cases')
    if not report['functions']:return
    bounds=complexity_bounds(report)
    mode=st.radio('Functions',['all','range'],index=1 if bounds and bounds[0]!=bounds[1] else 0,
                  format_func={'all':'All functions','range':'Complexity range'}.get,horizontal=True,key=f'mode_{job.name}')
    lower=upper=None
    if mode=='range':
        if bounds is None:st.info('Complexity unavailable. Select All functions to review the source.');return
        lo,hi=bounds;a,b=st.columns(2)
        if lo==hi: a.metric('From',lo);b.metric('To',hi);lower=upper=lo
        else:
            lower=int(a.number_input('From',min_value=lo,max_value=hi,value=lo,step=1,key=f'lo_{job.name}'))
            upper=int(b.number_input('To',min_value=lo,max_value=hi,value=lo,step=1,key=f'hi_{job.name}'))
        if upper<lower:st.error('To must be greater than or equal to From.');return
    preview=preview_selection(report,mode,lower,upper)
    selected_fids=list(dict.fromkeys(f['function_id'] for _,f in preview['selected'] if f.get('function_id')))
    target_fid='All selected functions'
    if selected_fids:
        target_fid=st.selectbox('Function scope',['All selected functions']+selected_fids,key=f'fid_{job.name}')
    count=1 if target_fid!='All selected functions' else len(preview['selected'])
    st.caption(f'{count} of {preview["total"]} functions selected · highest complexity first')
    if preview['unknown']:st.caption(f'{preview["unknown"]} function(s) have unknown complexity; use All functions to include them for review.')
    mt_manifests={'Disabled':None,'Baseline adapters':ROOT.parent/'configs'/'multi_tick_manifest.json','Defective variants':ROOT.parent/'configs'/'multi_tick_manifest_variant.json','Empty (no compatible adapters)':ROOT.parent/'configs'/'multi_tick_manifest_empty.json'}
    mt_choice=st.selectbox('Multi-tick scenario workflow',list(mt_manifests.keys()),key=f'mt_{job.name}')
    mt_manifest=mt_manifests[mt_choice]
    cols=st.columns(3)
    criteria=[k for col,k in zip(cols,CRITERIA) if col.checkbox(LABELS[k],value=(k=='statement'),key=f'cov_{k}_{job.name}')]
    st.caption('Coverage is a test-design objective; execution and measured coverage are Phase 3.')
    signature=(job.name,mode,lower,upper,target_fid,mt_choice,tuple(criteria))
    prior=st.session_state.get('active_generation')
    if st.button('Regenerate test cases' if prior and prior[0]==signature else 'Generate test cases',type='primary',disabled=not count or not criteria,key=f'generate_{job.name}'):
        st.session_state.pop('active_generation',None)
        def work():
            kn,cfg=generation_settings(job,st.session_state['profile'],criteria,ROOT)
            trials=st.session_state.setdefault('trials',{})
            # Resume interrupted work on identical selection/config; new analysis creates a new job.
            key=(signature,str(cfg))
            trial=trials.setdefault(key,uuid.uuid4().hex)
            if any((job/'generations').glob('*/*_'+trial+'/run.json')):
                trial=trials[key]=uuid.uuid4().hex
            ready=job/'preflight_attempts'/f'{uuid.uuid4().hex}.json'
            args=['generate',job,'--knowledge',kn,'--config',cfg,'--mode',mode,'--resume','--trial',trial,'--readiness-output',ready,'--exploratory']
            if lower is not None:args+=['--threshold',lower,'--upper-threshold',upper]
            if mt_manifest is not None:args+=['--multi-tick-manifest',mt_manifest]
            if target_fid!='All selected functions':args+=['--function-id',target_fid]
            status=st.empty();bar=st.progress(0)
            status.info('Preparing selected functions…')
            def progress():
                state=live_progress(job,trial)
                if state is None:return
                bar.progress(min(1.0,state['completed']/max(1,count)))
                status.info(f"{state['completed']}/{count} functions processed · {state['candidates']} saved candidates · {state['responses']+state['failed']}/{state['requests']} model requests finished" +
                            (f" · Current: {state['function']}" if state['function'] else ''))
            try:
                retained_request({'op':'materialize','mode':mode,'threshold':lower,'upper_threshold':upper})
                result=loads(child(args,14400,progress))
            except Exception:
                if ready.is_file():
                    actual=read_project_json(ready)
                    st.caption('Generation could not finish. Source and evidence checks are listed below.')
                    with st.expander('Function diagnostics'):
                        st.json(actual['rows'],expanded=False)
                raise
            path=Path(result['result_directory']).resolve()/'run.json'
            require(path.is_relative_to((job/'generations').resolve()),'unexpected generation directory')
            run=read_project_json(path);verify_export(run)
            require(run['snapshot'].get('coverage_criteria')==normalize_criteria(criteria),'coverage configuration mismatch')
            st.session_state['active_generation']=(signature,str(path))
            bar.progress(1.0);status.success('Generation finished. Review results below.')
        safe_ui(work)
    result=st.session_state.get('active_generation')
    if result and result[0]==signature:safe_ui(lambda:render_results(Path(result[1]),job))

def render_results(path,job):
    run=read_project_json(path);verify_export(run)
    st.divider();st.subheader('4. Test case results')
    records=sorted(case_records(run),key=lambda r:(r.get('ccn') is None,-(r.get('ccn') or 0)))
    selected=[r for r in run['results'] if r.get('selection')=='selected']
    cols=st.columns(3)
    cols[0].metric('Functions processed',len(selected));cols[1].metric('Test case candidates',len(records))
    cols[2].metric('Verified expectations',sum(c['expectation_status']=='EXPECTATION_VERIFIED' for c in records))
    st.caption('Requested: '+', '.join(LABELS[x] for x in run['snapshot']['coverage_criteria'])+' · Candidates are not executed tests.')
    if not records:st.warning('No valid candidates were generated. See function results below for reasons.')
    else:
        st.dataframe([{'Function':r['function'],'Test case':r['title'],'Setup':json.dumps(r['setup'],ensure_ascii=False),
                       'Inputs':json.dumps(r['calls'],ensure_ascii=False),'Expected output':json.dumps(r['expected'],ensure_ascii=False),
                       'Validation':r['expectation_status'],'Review':r['review']} for r in records],hide_index=True,use_container_width=True)
    st.markdown('**Function results**')
    st.dataframe([{'Function':r['function_id'],'CCN':r.get('ccn'),'Generation status':r['status'],
                   'Origin':r.get('origin',''),'Multi-tick':r.get('multi_tick_status',''),
                   'Candidates':sum(not c.get('superseded_by') for c in r.get('cases',[])),
                   'Unplanned targets':len(r.get('target_accounting',{}).get('not_planned',[])),
                   'Reason':'; '.join(function_failures(r)),
                   'Execution':('PASS (SYSTEM_CONSTRUCTED)' if r['multi_tick'].get('passed') else 'FAIL (SYSTEM_CONSTRUCTED)') if r.get('multi_tick') else 'Not executed'} for r in selected],hide_index=True,use_container_width=True)
    for r in selected:
        if r.get('multi_tick_status')=='UNSUPPORTED_NO_COMPATIBLE_ADAPTER':
            st.info(f"Multi-tick execution unsupported for {r['function_id']} (UNSUPPORTED_NO_COMPATIBLE_ADAPTER: no compatible adapter/scenario in selected manifest). Normal test-case generation ran instead.")
        if r.get('multi_tick'):
            mt=r['multi_tick']
            st.markdown(f"**Multi-tick execution (`{mt['origin']}`): `{r['function_id']}` — {'PASS' if mt['passed'] else 'FAIL'}**")
            st.json({'origin':mt['origin'],'passed':mt['passed'],'per_tick_observations':mt['per_tick_observations'],'assertion_outcomes':mt['assertion_outcomes']},expanded=True)
    with st.expander('Detailed failure reasons and unresolved targets'):
        st.json([{'function_id':r['function_id'],'reasons':function_failures(r),'unresolved':r.get('unresolved',[]),
                  'target_accounting':r.get('target_accounting',{}),'coverage_design':r.get('coverage_design',{})} for r in selected],expanded=False)
    st.markdown('**View and download candidate evidence**')
    st.caption('These downloads contain draft cases for review. A complete reviewed handoff is produced separately.')
    fmt=st.selectbox('Report format',['Excel','CSV','JSON','Text'],key=f'format_{path}')
    text=copy_text(run,records) if fmt=='Text' else None
    filenames={'Excel':'test_cases.xlsx','CSV':'test_cases.csv','JSON':'run.json','Text':'test_cases.txt'}
    mime={'Excel':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','CSV':'text/csv','JSON':'application/json','Text':'text/plain'}
    report_path=path.parent/filenames[fmt]
    if fmt!='Text' and not report_path.is_file():
        st.warning('This report is not available. The verified run remains saved.');return
    # Separate view action; download remains available after inspection.
    key=f'view_{path}_{fmt}'
    if st.button('View '+fmt,key=f'view_button_{path}_{fmt}'):st.session_state[key]=True
    if st.session_state.get(key):
        if fmt=='Excel':
            sheet=st.selectbox('Worksheet',excel_sheets(report_path),key=f'sheet_{path}')
            header,rows,more=preview_excel(report_path,sheet)
        elif fmt=='CSV':header,rows,more=preview_csv(report_path)
        elif fmt=='JSON':st.json(run,expanded=False)
        else:st.code(text,language='text')
        if fmt in ('Excel','CSV'):
            import pandas as pd
            st.dataframe(pd.DataFrame(rows,columns=header) if header else pd.DataFrame(rows),hide_index=True,use_container_width=True)
            if more:st.caption('Preview: first 200 rows. Download the full report for all rows.')
    st.download_button('Download '+fmt,text if fmt=='Text' else report_path.read_bytes(),file_name=filenames[fmt],mime=mime[fmt],key=f'download_{path}_{fmt}')

new_analysis()
job=safe_ui(lambda:active_job(RUNS,st.session_state.get('active_analysis')))
if job is not None:
    report=safe_ui(lambda:render_analysis(job))
    if report is not None:safe_ui(lambda:render_generation(job,report))
