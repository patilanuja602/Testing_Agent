"""Regression tests for the sequential UI and coverage-directed generation.
No installed Streamlit, Clang, or actual Qwen is required by these tests.
"""
import copy
import json
from pathlib import Path
import runpy
import tempfile
import types
import unittest
from unittest.mock import patch
from argparse import Namespace
from integration.paths import ROOT, create_job
from integration.ui_support import active_job, coverage_config, case_records, copy_text
from integration.knowledge_admin import initialize
from phase2.common import ContractError, read_json, write_new, canonical
from phase2.coverage_intent import normalize_criteria
from phase2.context import function_context, obligations, make_messages
from phase2.phase1_ingestion import build_selection
from phase2.pipeline import run_function
from phase2.knowledge import load_corpus, Retriever
from phase2.oracles import OracleRegistry
from phase2.cli import run, load_config

FIX=ROOT/'Phase2/examples/synthetic'


def fixture():
    s=build_selection((FIX/'phase1_export.json').read_bytes(),mode='all')
    r=s['rows'][0]
    return s,r


class CoverageTests(unittest.TestCase):
    def test_all_seven_nonempty_subsets(self):
        from itertools import combinations
        f=fixture()[1]['phase1_function']
        f['branch_facts']=[{'fact_id':'a','construct_kind':'if','condition':{'text':'x && y'},'body_range':{'start_offset':1}},{'fact_id':'c','construct_kind':'case'},{'fact_id':'compile','construct_kind':'if','is_compile_time':True,'condition':{'text':'true'}}]
        for k in range(1,4):
            for combo in combinations(('statement','branch','mcdc'),k):
                with self.subTest(combo=combo):
                    ids={t['id'] for t in obligations(f,list(combo))}
                    self.assertEqual(any(i.startswith('statement:') for i in ids),'statement' in combo)
                    self.assertEqual(any(i.startswith('branch:') for i in ids),'branch' in combo)
                    self.assertEqual(any(i.startswith('mcdc:') for i in ids),'mcdc' in combo)
                    self.assertIn('general:normal',ids)
                    self.assertFalse(any('compile' in i for i in ids))
                    if 'mcdc' in combo:self.assertIn('mcdc:a:independence',ids)
    def test_invalid_criteria(self):
        for bad in ([],['branch','branch'],['wrong'],'branch',None):
            with self.subTest(bad=bad),self.assertRaises(ContractError):normalize_criteria(bad)
    def test_canonical_order(self): self.assertEqual(normalize_criteria(['mcdc','statement','branch']),['statement','branch','mcdc'])
    def test_prompt_receives_criteria_and_actual_targets(self):
        s,r=fixture();ctx=function_context(r,s['phase1_export_sha256'],['statement','mcdc']);messages=make_messages(ctx,ctx['obligations'],[])
        data=json.loads(messages[1]['content']);self.assertEqual(data['coverage_criteria'],['statement','mcdc'])
        self.assertIn('statement:function',[x['id'] for x in data['targets']]);self.assertIn('never claim independence',messages[0]['content'])
    def test_criteria_do_not_change_source_identity(self):
        s,r=fixture();a=function_context(r,s['phase1_export_sha256']);b=function_context(r,s['phase1_export_sha256'],['statement','branch','mcdc']);self.assertEqual(a['source_id'],b['source_id']);self.assertEqual(a['function_snapshot_sha256'],b['function_snapshot_sha256'])
    def test_config_immutable_and_distinct(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);k=root/'kn';initialize(k,'demo');job=create_job(root/'runs');orig=(k/'config.json').read_bytes()
            a=coverage_config(job,k/'config.json',['branch']);b=coverage_config(job,k/'config.json',['branch','statement'])
            self.assertNotEqual(a,b);self.assertEqual(coverage_config(job,k/'config.json',['statement','branch']),b);self.assertEqual((k/'config.json').read_bytes(),orig)
            self.assertEqual(load_config(b)['coverage_criteria'],['statement','branch'])
            a.write_text('{}');self.assertRaises(ContractError,coverage_config,job,k/'config.json',['branch'])
    def test_mcdc_requires_two_cases(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'cfg.json';cfg=read_json(FIX/'config.json');cfg.update(coverage_criteria=['mcdc'],max_cases=1);write_new(p,cfg)
            with self.assertRaises(ContractError):load_config(p)
    def test_run_function_mcdc_pair_accounting_and_retry(self):
        s,r=fixture();r['phase1_function']['branch_facts']=[{'fact_id':'b','construct_kind':'if','condition':{'text':'x>0'},'availability':'available'}]
        class Model:
            context_size=50000;max_output=1000
            def __init__(self):self.calls=[]
            def count(self,m):return 100
            def generate(self,m):
                data=json.loads(m[1]['content']);self.calls.append(data)
                target=data['targets'][0]['id'];source=data['function']['source_id']
                case=copy.deepcopy(read_json(FIX/'responses.json')[0]['cases'][0]);case.update(target_ids=[target],evidence_ids=[source],oracle_class='UNKNOWN',expected=[])
                # Same stimulus on every attempt. It cannot constitute an MC/DC pair.
                return {'finish_reason':'stop','text':canonical({'cases':[case],'unresolved':[]}).decode()}
        model=Model();project=s['project_name'];ret=Retriever([]);reg=OracleRegistry({'version':'1.0','project':project,'rules':[]},project,[])
        result=run_function(r,s['phase1_export_sha256'],project,ret,model,reg,coverage_criteria=['mcdc'],attempts=2,batch_size=1)
        pair=result['coverage_design']['mcdc_pair_candidates']['mcdc:b:independence'];self.assertEqual(pair['status'],'PAIR_MISSING_OR_INCOMPLETE');self.assertEqual(pair['distinct_proposed_stimuli'],1)
        self.assertEqual(result['coverage_design']['measurement'],'NOT_MEASURED_PHASE3')
        self.assertTrue(any('Need at least two distinct' in str(c['review_feedback']) for c in model.calls))
        self.assertTrue(all(c['coverage_criteria']==['mcdc'] for c in model.calls))
    def test_fixture_cli_persists_coverage_and_copy(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);cfg=read_json(FIX/'config.json');cfg['coverage_criteria']=['statement'];write_new(p/'cfg.json',cfg)
            run(Namespace(config=p/'cfg.json',root=FIX,report=FIX/'phase1_export.json',source_root=None,mode='all',threshold=None,fixture=True,db=p/'db.sqlite',output=p/'run.json'),emit_summary=False)
            result=read_json(p/'run.json');self.assertEqual(result['snapshot']['coverage_criteria'],['statement']);self.assertIn('statement:function',[t['id'] for t in result['results'][0]['intent_targets']]);self.assertTrue(case_records(result));self.assertIn('NOT MEASURED',copy_text(result));self.assertNotIn('>95%',copy_text(result))


class SessionTests(unittest.TestCase):
    def test_old_jobs_never_selected_without_session_id(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);job=create_job(root);write_new(job/'analysis_manifest.json',{})
            self.assertIsNone(active_job(root,None));self.assertEqual(active_job(root,job.name),job)
            with self.assertRaises(ContractError):active_job(root,'../../etc')
    def test_startup_only_upload_no_results_even_with_previous_jobs(self):
        # Simulate Streamlit widget calls to test the actual top-level routing.
        # This is not a browser smoke test; real Streamlit is unavailable here.
        class Expander:
            def __enter__(self):return self
            def __exit__(self,*a):pass
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);job=create_job(root/'runs');write_new(job/'analysis_manifest.json',{})
            st=types.ModuleType('streamlit');st.session_state={'job_id':job.name}; headings=[]; callbacks=[]
            st.set_page_config=lambda **k:None;st.title=lambda *a,**k:None;st.caption=lambda *a,**k:None;st.subheader=lambda label:headings.append(label)
            st.expander=lambda *a,**k:Expander();st.radio=lambda label,options,**k:options[0]
            def upload(*a,**k):callbacks.append(k['on_change']);return [] if k.get('accept_multiple_files') else None
            st.file_uploader=upload;st.text_input=lambda *a,**k:'';st.text_area=lambda *a,**k:'';st.multiselect=lambda *a,**k:['C','C++'];st.button=lambda *a,**k:False
            with patch.dict('sys.modules',{'streamlit':st}),patch('integration.paths.ROOT',root):runpy.run_path(str(ROOT/'app.py'))
            self.assertEqual(headings,['1. Upload source code'])
            st.session_state.update(active_analysis=job.name,active_generation=('old','old'))
            callbacks[0]();self.assertNotIn('active_analysis',st.session_state);self.assertNotIn('active_generation',st.session_state);self.assertTrue(job.exists())

if __name__=='__main__':unittest.main()
