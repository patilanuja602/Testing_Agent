"""Tests for the simplified frontend; no native compiler or model required."""
import json, tempfile, unittest, types, runpy, sys
from pathlib import Path
from unittest.mock import patch
from integration.paths import ROOT, create_job
from integration.simple_frontend import (upload_profile, generation_settings, local_config_path, DEMO_KNOWLEDGE,
    generation_lock, live_progress, preview_csv, preview_excel, excel_sheets, function_failures)
from phase2.common import read_json, write_new, ContractError
from phase2.store import Store
from phase2.model import LocalLlama
from phase2.contracts import response_schema, scoped_response_schema

class SimpleFrontendTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name);self.root=self.base/'platform';self.root.mkdir()
        cfg=read_json(ROOT/'Phase2/config/local_config.template.json')
        cfg['model']['gguf_path']='/tmp/example.gguf'
        cfg.update(batch_size=3,max_cases=2,attempts=1)
        self.cfg=self.base/'config.json';write_new(self.cfg,cfg)
        self.env={'AI_TESTING_MODEL_CONFIG':str(self.cfg)}
        self.job=create_job(self.root/'runs')
        # initialize() references the installed template; deliberately never grants approvals.
    def upload(self,name,data):return types.SimpleNamespace(name=name,getvalue=lambda:data)
    def test_exact_reference_profile_only(self):
        ref=self.root/'Phase2/examples/synthetic/bounded_add.c';ref.parent.mkdir(parents=True)
        data=b'int bounded_add(int a,int b){return a+b;}';ref.write_bytes(data)
        kn=self.root/DEMO_KNOWLEDGE;kn.mkdir(parents=True)
        write_new(kn/'corpus.json',{});write_new(kn/'oracles.json',{})
        profile=upload_profile([self.upload('bounded_add.c',data)],self.root,{})
        self.assertTrue(profile['reference']);self.assertEqual(profile['flags'],'-std=c11')
        self.assertFalse(upload_profile([self.upload('bounded_add.c',data+b' ')],self.root,{})['reference'])
        self.assertFalse(upload_profile([self.upload('different.c',data)],self.root,{})['reference'])
        self.assertFalse(upload_profile([self.upload('bounded_add.c',data)],self.root,{'AI_TESTING_PROJECT_NAME':'client'})['reference'])
        self.assertFalse(upload_profile([self.upload('bounded_add.c',data),self.upload('x.h',b'')],self.root,{})['reference'])
    def test_default_empty_knowledge_and_coverage_preserved(self):
        profile=upload_profile([self.upload('client.zip',b'zip')],self.root,{})
        kn,cfg=generation_settings(self.job,profile,['mcdc','statement','branch'],self.root,self.env)
        self.assertEqual(read_json(kn/'corpus.json')['documents'],[])
        self.assertEqual(read_json(kn/'oracles.json')['rules'],[])
        self.assertEqual(read_json(cfg)['coverage_criteria'],['statement','branch','mcdc'])
        self.assertEqual(read_json(cfg)['max_cases'],2)
        self.assertNotIn('coverage_criteria',read_json(self.cfg))
        self.assertEqual(generation_settings(self.job,profile,['branch','mcdc','statement'],self.root,self.env),(kn,cfg))
    def test_approved_knowledge_never_attaches_to_other_project(self):
        from integration.knowledge_admin import initialize
        kn=self.base/'approved';initialize(kn,'different')
        profile=upload_profile([self.upload('client.zip',b'zip')],self.root,{'AI_TESTING_KNOWLEDGE_ROOT':str(kn)})
        with self.assertRaisesRegex(ContractError,'different project'):
            generation_settings(self.job,profile,['statement'],self.root,self.env)
        self.assertFalse((self.job/'knowledge').exists())
    def test_explicit_config_missing_fails(self):
        with self.assertRaisesRegex(ContractError,'unavailable'):
            local_config_path(self.root,{'AI_TESTING_MODEL_CONFIG':str(self.base/'missing.json')})
    def test_generation_lock_releases_and_blocks_other_jobs(self):
        with generation_lock(self.root):
            with self.assertRaisesRegex(ContractError,'Another generation'):
                with generation_lock(self.root):pass
        with generation_lock(self.root):pass
    def test_live_progress_only_committed_selected_cases(self):
        d=self.job/'generations/range_12_12/abc_trial1';d.mkdir(parents=True)
        with Store(d/'run.sqlite',{}) as s:
            s.event('FUNCTION_STARTED',{'function_id':'foo','row_index':0})
            s.event('GENERATION_STARTED',{'row_index':0})
            s.event('GENERATION_FINISHED',{'row_index':0})
            state=live_progress(self.job,'trial1')
            self.assertEqual((state['completed'],state['candidates'],state['requests'],state['responses']),(0,0,1,1))
            s.save(0,{'selection':'selected','status':'CANDIDATES_REVIEW_REQUIRED','cases':[{}, {'superseded_by':'other'}]})
            s.save(1,{'selection':'excluded','status':'EXCLUDED','cases':[]})
            state=live_progress(self.job,'trial1')
            self.assertEqual((state['completed'],state['candidates']),(1,1))
        self.assertIsNone(live_progress(self.job,'not-this-trial'))
    def test_csv_and_excel_view_is_bounded_and_read_only(self):
        from openpyxl import Workbook
        csv=self.base/'report.csv';csv.write_text('Input,Expected\n1,2\n3,4\n5,6\n',encoding='utf8')
        self.assertEqual(preview_csv(csv,2),(['Input','Expected'],[['1','2'],['3','4']],True))
        xlsx=self.base/'report.xlsx';w=Workbook();s=w.active;s.title='Test Cases'
        for row in [('Input','Expected'),(1,2),(3,4),(5,6)]:s.append(row)
        w.save(xlsx);w.close();before=xlsx.read_bytes()
        self.assertEqual(excel_sheets(xlsx),['Test Cases'])
        self.assertEqual(preview_excel(xlsx,'Test Cases',2),(['Input','Expected'],[[1,2],[3,4]],True))
        self.assertEqual(xlsx.read_bytes(),before)
    def test_failure_summary_includes_schema_and_model_error(self):
        r={'status':'NO_VALID_CANDIDATES','reasons':['source issue'],'unresolved':[{'reason':'EVIDENCE_GAP'}],
           'attempts':[{'error':'truncated'},{'schema_errors':[{'error':'invalid case count'},{'error':'invalid case count'}]}]}
        self.assertEqual(function_failures(r),['source issue','EVIDENCE_GAP','truncated','invalid case count'])
    def test_scoped_schema_exact_ids_and_base_unchanged(self):
        base=response_schema(2)
        messages=[{'role':'system','content':'x'},{'role':'user','content':json.dumps({
            'prompt_version':'phase2-test','current_batch_target_ids':['a','b'],'permitted_evidence_ids':['source:x']})}]
        schema=scoped_response_schema(base,messages)
        fields=schema['properties']['cases']['items']['properties']
        self.assertEqual(fields['target_ids']['items']['enum'],['a','b'])
        self.assertEqual(fields['evidence_ids']['items']['enum'],['source:x'])
        self.assertEqual(schema['properties']['cases']['maxItems'],2)
        self.assertEqual(base['properties']['cases']['items']['properties']['target_ids']['items'],{'type':'string'})
        self.assertEqual(scoped_response_schema(base,[]),base)
    def test_exact_token_count_reused_only_for_same_prompt(self):
        m=LocalLlama.__new__(LocalLlama)
        calls=[]
        def request(path,payload):
            calls.append(path)
            return {'prompt':'x'} if path=='/apply-template' else {'tokens':[1,2,3]}
        m._request=request
        self.assertEqual(m.count([{'role':'user','content':'a'}]),3)
        self.assertEqual(m.count([{'role':'user','content':'a'}]),3)
        self.assertEqual(calls,['/apply-template','/tokenize'])
        self.assertEqual(m.count([{'role':'user','content':'b'}]),3)
        self.assertEqual(len(calls),4)
    def test_hidden_admin_controls_are_not_widgets(self):
        source=(ROOT/'app.py').read_text()
        for label in ('Approved knowledge directory','Model/retrieval configuration JSON','Trial ID','Allow exploratory candidates','Build configuration (optional)'):
            self.assertNotIn(label,source)
        self.assertIn("st.button('Analyze'",source)
        self.assertIn("st.button('View '+fmt",source)
        self.assertIn("st.download_button('Download '+fmt",source)

if __name__=='__main__':unittest.main()
