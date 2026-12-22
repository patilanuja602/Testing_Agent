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
    def test_render_generation_multi_tick_widgets_and_exact_function_id(self):
        import importlib
        target_fid='while_do_else_node.cpp|C++|BT::WhileDoElseNode::tick()'
        other_fid='reactive_sequence.cpp|C++|BT::ReactiveSequence::tick()'
        report={'functions':[
            {'function_id':target_fid,'ccn':10,'file':'while_do_else_node.cpp','function':'BT::WhileDoElseNode::tick','language':'C++'},
            {'function_id':other_fid,'ccn':14,'file':'reactive_sequence.cpp','function':'BT::ReactiveSequence::tick','language':'C++'},
        ]}
        gen_dir=self.job/'generations/all/fake_run'
        gen_dir.mkdir(parents=True)
        run_json_path=gen_dir/'run.json'
        # Minimal valid export structure for verify_export mock
        write_new(run_json_path,{'snapshot':{'coverage_criteria':['statement'],'selection_counts':{'selected':1,'excluded':1,'unclassified':0}},'audit_head':'0'*64,'results':[],'events':[]})

        labels=[]
        captured_args=[]
        class _Col:
            def metric(self,*a,**k):pass
            def number_input(self,*a,**k):return 1
            def checkbox(self,label,value=False,**k):return value
        class _Box:
            def info(self,*a,**k):pass
            def success(self,*a,**k):pass
            def progress(self,*a,**k):pass
        fake_st=types.SimpleNamespace(
            session_state={'profile':{'project':'bt','languages':['C++'],'flags':'-std=c++17'},'trials':{}},
            set_page_config=lambda **k:None,title=lambda *a:None,caption=lambda *a:None,
            divider=lambda:None,subheader=lambda *a:None,file_uploader=lambda *a,**k:None,
            markdown=lambda *a,**k:None,info=lambda *a,**k:None,warning=lambda *a,**k:None,
            error=lambda *a,**k:None,dataframe=lambda *a,**k:None,json=lambda *a,**k:None,
            empty=lambda:_Box(),progress=lambda *a:_Box(),columns=lambda n:[_Col() for _ in range(n)],
            radio=lambda label,options,**k:(labels.append(label) or 'all'),
            selectbox=lambda label,options,**k:(labels.append(label) or (target_fid if label=='Function scope' else ('Baseline adapters' if label=='Multi-tick scenario workflow' else options[0]))),
            button=lambda label,**k:(label in ('Generate test cases','Regenerate test cases')),
            file_name='',
        )
        with patch.dict(sys.modules,{'streamlit':fake_st}):
            sys.modules.pop('app',None)
            app_mod=importlib.import_module('app')
            with patch.object(app_mod,'generation_settings',return_value=(self.job,self.cfg)), \
                 patch.object(app_mod,'retained_request',return_value=False), \
                 patch.object(app_mod,'verify_export',return_value=True), \
                 patch.object(app_mod,'render_results',return_value=None), \
                 patch.object(app_mod,'child',side_effect=lambda args,timeout,progress=None:(captured_args.append(list(args)) or json.dumps({'result_directory':str(gen_dir)}))):
                app_mod.render_generation(self.job,report)
        self.assertIn('Function scope',labels)
        self.assertIn('Multi-tick scenario workflow',labels)
        self.assertEqual(len(captured_args),1)
        cli_args=captured_args[0]
        self.assertIn('--function-id',cli_args)
        self.assertEqual(cli_args[cli_args.index('--function-id')+1],target_fid)
        self.assertIn('--multi-tick-manifest',cli_args)
        self.assertTrue(str(cli_args[cli_args.index('--multi-tick-manifest')+1]).endswith('multi_tick_manifest.json'))
    def test_range_with_exact_function_id_aligns_preflight_and_generation(self):
        from integration import workflow
        from integration.knowledge_admin import initialize
        src_dir=self.job/'sources';(src_dir/'src/controls').mkdir(parents=True)
        w_src='// while_do_else\nNodeStatus tick() { return NodeStatus::SUCCESS; }\n'
        o_src='// other\nNodeStatus tick() { return NodeStatus::FAILURE; }\n'
        (src_dir/'src/controls/while_do_else_node.cpp').write_text(w_src,encoding='utf-8')
        (src_dir/'src/controls/other_node.cpp').write_text(o_src,encoding='utf-8')
        w_fid='src/controls/while_do_else_node.cpp|C++|BT::WhileDoElseNode::tick()'
        o_fid='src/controls/other_node.cpp|C++|BT::OtherNode::tick()'
        import hashlib
        def _fn(fid,frel,name,body,src):
            pre=src.split(body)[0]
            return {
                'function_id':fid,'file':frel,'function':name,'language':'C++','ccn':11,'analysis_status':'Successful',
                'origin':'source','configuration':'user flags','configuration_metadata':{},
                'usr':'c:@N@BT@F@tick','usr_availability':'available',
                'start_line':2,'end_line':2,'signature':name+'()','parameters':0,'parameters_info':[],
                'parameters_availability':'available','return_type_info':{'type_spelling':'NodeStatus','canonical_type':'BT::NodeStatus','availability':'available'},
                'type_dependencies_availability':'available','type_dependencies':[],
                'branch_facts':[],'branch_facts_availability':'available',
                'call_dependencies':[],'call_dependencies_availability':'available',
                'variable_dependencies':[],'variable_dependencies_availability':'available',
                'source_metadata':{'source_body':body,'has_body':True,'body_availability':'available','sha256_availability':'available','file_sha256':hashlib.sha256(src.encode()).hexdigest(),'declaration_range':{'file':frel,'start_line':2,'end_line':2,'start_col':1,'end_col':len(body)+1,'start_offset':len(pre),'end_offset':len(pre)+len(body),'availability':'available'},'body_range':{'file':frel,'start_line':2,'end_line':2,'start_col':1,'end_col':len(body)+1,'start_offset':len(pre),'end_offset':len(pre)+len(body),'availability':'available'}},
            }
        export_doc={
            'project':'bt_test','project_name':'bt_test','schema_version':'1.0.0','origin':'source',
            'summary':{'functions_total':2},
            'metadata':{'project':'bt_test','files_failed':0,'errors':[],'skipped':[],'file_results':[]},
            'functions':[
                _fn(w_fid,'src/controls/while_do_else_node.cpp','BT::WhileDoElseNode::tick','NodeStatus tick() { return NodeStatus::SUCCESS; }',w_src),
                _fn(o_fid,'src/controls/other_node.cpp','BT::OtherNode::tick','NodeStatus tick() { return NodeStatus::FAILURE; }',o_src),
            ],
        }
        write_new(self.job/'phase1_export.json',export_doc)
        kn=self.base/'kn';initialize(kn,'bt_test')
        mt_manifest=self.base/'mt.json'
        write_new(mt_manifest,{'functions':{w_fid:{'scenario':'s.json','reference':'r.json','adapter':'a.bin'}}})
        fake_mt={'origin':'SYSTEM_CONSTRUCTED','multi_tick_status':'EXECUTED','passed':True,'per_tick_observations':{'tick1':{'return':'RUNNING'}},'assertion_outcomes':{'passed':True}}
        gguf=self.base/'model.gguf';gguf.write_bytes(b'GGUF')
        cfg_doc=read_json(self.cfg)
        cfg_doc['model'].update(gguf_path=str(gguf),gguf_sha256=hashlib.sha256(b'GGUF').hexdigest(),operator_attestation='TEST_LOCAL')
        cfg2=self.base/'cfg2.json';write_new(cfg2,cfg_doc)
        ready_out=self.job/'preflight_attempts/check.json';ready_out.parent.mkdir(parents=True,exist_ok=True)
        with patch('integration.workflow.materialize_selection',return_value=self.job/'phase1_export.json'), \
             patch('phase2.cli.LocalLlama',return_value=types.SimpleNamespace(snapshot={'backend':'mock'})), \
             patch('phase2.multi_tick_constructor.run_multi_tick_if_supported',side_effect=lambda fid,m:(fid==w_fid,fake_mt if fid==w_fid else {'multi_tick_status':'UNSUPPORTED_NO_COMPATIBLE_ADAPTER'})):
            out_dir=workflow._generate_unlocked(self.job,kn,cfg2,mode='range',threshold=11,upper_threshold=11,exploratory=True,readiness_output=ready_out,multi_tick_manifest=mt_manifest,function_id=[w_fid])
        pre_doc=read_json(ready_out)
        run_doc=read_json(out_dir/'run.json')
        pre_selected=[r['function_id'] for r in pre_doc['rows'] if r['selection']=='selected']
        run_selected=[r['function_id'] for r in run_doc['results'] if r['selection']=='selected']
        self.assertEqual(pre_selected,[w_fid])
        self.assertEqual(run_selected,[w_fid])
        self.assertEqual(run_doc['results'][0]['status'],'SYSTEM_CONSTRUCTED',run_doc['results'][0].get('reasons'))
        self.assertTrue(run_doc['results'][0]['multi_tick']['passed'])

    def test_oversized_project_all_functions_exports_and_resumes(self):
        from integration import workflow
        from integration.knowledge_admin import initialize
        from phase2 import pipeline
        from phase2.common import file_sha, read_project_json
        from phase2.store import verify_export

        report = self.job/'phase1_export.json'
        rows = [
            {'function_id': f'fixture.c|C|f{i}()', 'ccn': i + 1, 'notes': 'x' * 2048}
            for i in range(20)
        ]
        write_new(report, {'schema_version': '1.0.0', 'origin': 'source', 'project_name': 'large_fixture',
                           'summary': {'functions_total': len(rows)}, 'functions': rows})
        (self.job/'sources').mkdir()
        write_new(self.job/'analysis_manifest.json', {'version': '1.0', 'report_sha256': file_sha(report), 'files': {}})
        self.assertGreater(report.stat().st_size, 8192)
        knowledge = self.base/'knowledge'
        initialize(knowledge, 'large_fixture')
        original = pipeline.run_function
        calls = []

        def interrupt(row, *args, **kwargs):
            calls.append(row['row_index'])
            if len(calls) == 2:
                raise RuntimeError('simulated interruption')
            return original(row, *args, **kwargs)

        # Test the real project-report routing with a smaller per-record cap.
        with patch('phase2.phase1_ingestion.MAX_BYTES', 8192), \
             patch('phase2.cli.save_blocked'), \
             patch('phase2.pipeline.run_function', side_effect=interrupt):
            with self.assertRaisesRegex(RuntimeError, 'simulated interruption'):
                workflow.generate(self.job, knowledge, self.cfg, mode='all')
            out = workflow.generate(self.job, knowledge, self.cfg, mode='all', resume=True)
        self.assertEqual(calls.count(calls[0]), 1)
        run = read_project_json(out/'run.json', record_limit=8192)
        verify_export(run)
        self.assertEqual([row['function_id'] for row in run['results']],
                         [row['function_id'] for row in rows])
        self.assertTrue(all(row['selection'] == 'selected' for row in run['results']))
        self.assertEqual(run['snapshot']['phase1_export_sha256'], file_sha(report))


if __name__=='__main__':unittest.main()
