"""Regression and adversarial controls using synthetic evidence only."""
from __future__ import annotations
import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from phase2.common import *
from phase2.knowledge import load_corpus, Retriever, markdown_sections, applicable
from phase2.context import function_context,obligations
from phase2.contracts import validate_response, typed_compatibility
from phase2.oracles import evaluate,Undefined,OracleRegistry
from phase2.phase1_ingestion import build_selection,InputError
from phase2.model import FixtureModel,LocalLlama
from phase2.pipeline import run_function,run_selection
from phase2.store import Store
from phase2.benchmark import case_metrics,retrieval_metrics
from phase2.extraction import extract_draft
from phase2.review import review_package

FIXTURE=Path(__file__).resolve().parents[1]/'examples'/'synthetic'

def load():
    raw=(FIXTURE/'phase1_export.json').read_bytes(); selection=build_selection(raw,mode='all'); row=selection['rows'][0]; project=selection['project_name']; ctx=function_context(row,selection['phase1_export_sha256']); manifest=read_json(FIXTURE/'corpus.json'); chunks=load_corpus(FIXTURE,manifest,project=project); oracle=read_json(FIXTURE/'oracles.json'); responses=read_json(FIXTURE/'responses.json'); return selection,row,ctx,project,manifest,chunks,oracle,responses

def op(o,a,b):return {'op':o,'left':a,'right':b}
def con(n):return {'op':'const','value':n}

class StrictTests(unittest.TestCase):
    def test_nonfinite_overflow(self):
        with self.assertRaises(ContractError): loads('{"x":1e999}')
    def test_duplicate_keys(self):
        with self.assertRaises(ContractError): loads('{"x":1,"x":2}')
    def test_lone_surrogate(self):
        with self.assertRaises(ContractError): loads('"\\ud800"')
    def test_exclusive_output(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x'; write_new(p,{'a':1})
            with self.assertRaises(FileExistsError): write_new(p,{'a':2})
            self.assertEqual(read_json(p),{'a':1})
    def test_path_traversal(self):
        with self.assertRaises(ContractError): confined(FIXTURE,'../outside')
    def test_actual_serializer_fixture(self):
        s,row,ctx,*_=load(); self.assertEqual(s['counts']['ready_for_context'],1);self.assertEqual(ctx['function']['parameters_info'][0]['canonical_type'],'int')
    def test_duplicate_branch_ids(self):
        _,_,ctx,*_=load(); f=copy.deepcopy(ctx['function']); f['branch_facts']=[{'fact_id':'a'},{'fact_id':'a'}]
        with self.assertRaises(ContractError): obligations(f)
    def test_branch_targets_not_coverage(self):
        _,_,ctx,*_=load();f=copy.deepcopy(ctx['function']);f['branch_facts']=[{'fact_id':'b','construct_kind':'else_if','condition':{'text':'x>1'}},{'fact_id':'c','construct_kind':'if','is_compile_time':True}];ids={x['id'] for x in obligations(f)};self.assertIn('branch:b:true',ids);self.assertIn('branch:b:false',ids);self.assertFalse(any(x.startswith('branch:c') for x in ids))
    def test_wrong_param_indices(self):
        s,row,ctx,*_=load(); row['phase1_function']['parameters_info'][1]['index']=0
        with self.assertRaises(ContractError): function_context(row,s['phase1_export_sha256'])

class CorpusTests(unittest.TestCase):
    def setUp(self): self.s,self.row,self.ctx,self.project,self.m,self.chunks,self.o,self.rs=load()
    def test_hash_identity(self): self.assertEqual(self.chunks[0].content_sha256,sha(self.chunks[0].text.encode()))
    def test_conditional_fails(self):
        self.m['documents'][0]['status']='CONDITIONAL'
        with self.assertRaises(ContractError): load_corpus(FIXTURE,self.m,project=self.project)
    def test_hold_fails(self):
        self.m['documents'][0]['status']='HOLD'
        with self.assertRaises(ContractError):load_corpus(FIXTURE,self.m,project=self.project)
    def test_reference_excluded(self):
        self.m['documents'][0]['category']='DEVELOPER_REFERENCE'
        with self.assertRaises(ContractError): load_corpus(FIXTURE,self.m,project=self.project)
    def test_missing_license(self):
        self.m['documents'][0]['license']='UNKNOWN'
        with self.assertRaises(ContractError): load_corpus(FIXTURE,self.m,project=self.project)
    def test_original_hash(self):
        self.m['documents'][0]['original_sha256']='a'*64
        with self.assertRaises(ContractError): load_corpus(FIXTURE,self.m,project=self.project)
    def test_extraction_hash(self):
        self.m['documents'][0]['extracted_sha256']='a'*64
        with self.assertRaises(ContractError): load_corpus(FIXTURE,self.m,project=self.project)
    def test_span_hash(self):
        self.m['documents'][0]['sections'][0]['sha256']='a'*64
        with self.assertRaises(ContractError):load_corpus(FIXTURE,self.m,project=self.project)
    def test_duplicate_document(self):
        self.m['documents'].append(copy.deepcopy(self.m['documents'][0]))
        with self.assertRaises(ContractError):load_corpus(FIXTURE,self.m,project=self.project)
    def test_overlap(self):
        d=self.m['documents'][0]; d['sections'].append(copy.deepcopy(d['sections'][0]))
        with self.assertRaises(ContractError):load_corpus(FIXTURE,self.m,project=self.project)
    def test_missing_exact_applicability(self):
        self.m['documents'][0]['function_ids']=[]
        with self.assertRaises(ContractError):load_corpus(FIXTURE,self.m,project=self.project)
    def test_other_project(self):
        self.m['documents'][0]['project']='other'
        with self.assertRaises(ContractError):load_corpus(FIXTURE,self.m,project=self.project)
    def test_scope_retrieval(self):
        f=copy.deepcopy(self.ctx['function']);f['configuration']='Other';self.assertEqual(Retriever(self.chunks).retrieve('sum',f,self.project),[])
    def test_language_filter(self):
        f=copy.deepcopy(self.ctx['function']);f['language']='C++';self.assertEqual(Retriever(self.chunks).retrieve('sum',f,self.project),[])
    def test_no_match(self): self.assertEqual(Retriever(self.chunks).retrieve('uart zephyr',self.ctx['function'],self.project),[])
    def test_bm25(self): self.assertEqual(Retriever(self.chunks).retrieve('bounded_add',self.ctx['function'],self.project)[0]['evidence']['evidence_id'],self.chunks[0].evidence_id)
    def test_dense_unsupported(self):
        with self.assertRaises(ContractError):Retriever(self.chunks).retrieve('sum',self.ctx['function'],self.project,mode='dense')
    def test_hybrid(self):
        class MockDense:
            def rank(self,q,cs):return {c.evidence_id:.8 for c in cs}
        hit=Retriever(self.chunks,MockDense()).retrieve('sum',self.ctx['function'],self.project,mode='hybrid')[0];self.assertGreater(hit['rank_score'],1/61)
    def test_markdown_fence(self):
        sections=list(markdown_sections('# A\n```c\n# not heading\n```\n## B\ntext\n'));self.assertEqual(sections,[('A',1,4),('A / B',5,6)])
    def test_unclosed_fence(self):
        with self.assertRaises(ContractError):list(markdown_sections('# A\n```c\ncode\n'))
    def test_html_draft(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.html';p.write_text('<nav>bad</nav><h1>Rule</h1><script>bad</script><pre>int x;\n int y;</pre>');text,report=extract_draft(p);self.assertNotIn('bad',text);self.assertIn('int y;',text);self.assertEqual(report['status'],'DRAFT_NOT_APPROVED')
    def test_rst_include(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.rst';p.write_text('.. literalinclude:: x.c\n');_,report=extract_draft(p);self.assertIn('UNRESOLVED_EXTERNAL_INCLUDE',report['issues'])
    def test_oversize(self):
        with self.assertRaises(ContractError):load_corpus(FIXTURE,self.m,project=self.project,max_section_chars=10)

class ContractOracleTests(unittest.TestCase):
    def setUp(self):self.s,self.row,self.ctx,self.project,self.m,self.chunks,self.o,self.rs=load();self.retriever=Retriever(self.chunks);self.hits=self.retriever.retrieve('sum',self.ctx['function'],self.project);self.reg=OracleRegistry(self.o,self.project,self.chunks)
    def parse(self,raw):return validate_response(raw,self.ctx,self.ctx['obligations'],self.hits)
    def test_case_shape(self): self.assertEqual(len(self.parse(self.rs[0])[0]),3)
    def test_invented_evidence(self):
        self.rs[0]['cases'][0]['evidence_ids']=['fake'];self.assertEqual(len(self.parse(self.rs[0])[1]),1)
    def test_invented_target(self):
        self.rs[0]['cases'][0]['target_ids']=['fake'];self.assertEqual(len(self.parse(self.rs[0])[1]),1)
    def test_model_cannot_self_approve(self):
        self.rs[0]['cases'][0]['verified']=True;self.assertEqual(len(self.parse(self.rs[0])[1]),1)
    def test_arity(self):
        self.rs[0]['cases'][0]['calls'][0]['arguments'].pop();self.assertEqual(len(self.parse(self.rs[0])[1]),1)
    def test_wrong_type(self):
        self.rs[0]['cases'][0]['calls'][0]['arguments'][0]['value']={'kind':'bool','value':True};self.assertEqual(len(self.parse(self.rs[0])[1]),1)
    def test_pointer_numeric_rejected(self):
        with self.assertRaises(ContractError):typed_compatibility({'kind':'int','value':123},{'is_pointer':True})
    def test_wrong_return_type(self):
        self.rs[0]['cases'][0]['expected'][0]['value']={'kind':'text','value':'9'};self.assertEqual(len(self.parse(self.rs[0])[1]),1)
    def test_oracle_contradiction(self): self.assertEqual(self.reg.check(self.rs[0]['cases'][0],self.ctx,[self.chunks[0].evidence_id])['status'],'CONTRADICTED')
    def test_oracle_pass(self): self.assertEqual(self.reg.check(self.rs[0]['cases'][1],self.ctx,[self.chunks[0].evidence_id])['status'],'EXPECTATION_VERIFIED')
    def test_no_grounding(self):self.assertEqual(self.reg.check(self.rs[0]['cases'][1],self.ctx,[])['status'],'MISSING_GROUNDING')
    def test_domain(self):
        c=self.rs[0]['cases'][1];c['calls'][0]['arguments'][0]['value']['value']=101;self.assertEqual(self.reg.check(c,self.ctx,[self.chunks[0].evidence_id])['status'],'UNVERIFIED')
    def test_oracle_snapshot(self):
        self.ctx['function_snapshot_sha256']='b'*64;self.assertEqual(self.reg.check(self.rs[0]['cases'][1],self.ctx,[self.chunks[0].evidence_id])['status'],'UNVERIFIED')
    def test_conflicting_rules(self):
        rule=copy.deepcopy(self.o['rules'][0]);rule['rule_id']='contradict';rule['expression']=con(22);self.o['rules'].append(rule);reg=OracleRegistry(self.o,self.project,self.chunks);self.assertEqual(reg.check(self.rs[0]['cases'][1],self.ctx,[self.chunks[0].evidence_id])['status'],'CONFLICT')
    def test_div_truncation(self):self.assertEqual(evaluate(op('div',con(-7),con(3)),[],[-100,100]),-2)
    def test_mod_sign(self):self.assertEqual(evaluate(op('mod',con(-7),con(3)),[],[-100,100]),-1)
    def test_div_zero(self):
        with self.assertRaises(Undefined):evaluate(op('div',con(7),con(0)),[],[-100,100])
    def test_overflow(self):
        with self.assertRaises(Undefined):evaluate(op('add',con(99),con(2)),[],[-100,100])
    def test_min_div_minus_one(self):
        with self.assertRaises(Undefined):evaluate(op('div',con(-128),con(-1)),[],[-128,127])
    def test_short_circuit(self):self.assertEqual(evaluate(op('and',con(0),op('div',con(1),con(0))),[],[-100,100]),0)
    def test_unsupported_expression(self):
        with self.assertRaises(ContractError):evaluate({'op':'exec','left':con(1),'right':con(2)},[],[-100,100])
    def test_prompt_observation_target_rules(self):
        from phase2.context import make_messages
        sys_prompt=make_messages(self.ctx,self.ctx['obligations'],self.hits)[0]['content']
        for needle in ('case.target_ids','kind="return"','must be exactly "return"','param:<index>','zero-based call index','Structural JSON example:'):
            self.assertIn(needle,sys_prompt)
    def test_return_observation_target_validation(self):
        good,errs,_=self.parse(self.rs[0])
        self.assertEqual(len(good),3); self.assertEqual(errs,[])
        bad=copy.deepcopy(self.rs[0])
        bad['cases'][0]['expected'][0]['target']='general:normal'
        accepted,errs,_=self.parse(bad)
        self.assertEqual(len(accepted),2)
        self.assertEqual(errs,[{'index':0,'error':'return observation must use target="return"; place coverage target IDs in case.target_ids'}])
        void_ctx=copy.deepcopy(self.ctx)
        void_ctx['function']['return_type_info']={'canonical_type':'void','spelling':'void','availability':'available'}
        _,void_errs,_=validate_response(self.rs[0],void_ctx,void_ctx['obligations'],self.hits)
        self.assertTrue(any('return observation invalid for void function' in e['error'] for e in void_errs))
    def test_dynamic_oracle_metadata_and_scope_filtering(self):
        from phase2.context import make_messages
        msgs=make_messages(self.ctx,self.ctx['obligations'][:2],self.hits,oracles=self.reg)
        payload=json.loads(msgs[1]['content'])
        self.assertEqual(len(payload['applicable_oracles']),1)
        meta=payload['applicable_oracles'][0]
        self.assertEqual(meta['rule_id'],self.o['rules'][0]['rule_id'])
        self.assertEqual(meta['oracle_class'],'DERIVED')
        self.assertEqual(meta['evidence_ids'],self.o['rules'][0]['evidence_ids'])
        self.assertIn('bounds',meta['applicability'])
        self.assertNotIn('expression',meta)
        self.assertNotIn('expected',meta)
        # Scope filtering: snapshot mismatch, function_id mismatch, configuration mismatch, missing supplied evidence
        bad_snap=copy.deepcopy(self.ctx); bad_snap['function_snapshot_sha256']='a'*64
        self.assertEqual(json.loads(make_messages(bad_snap,self.ctx['obligations'][:1],self.hits,oracles=self.reg)[1]['content'])['applicable_oracles'],[])
        bad_fn=copy.deepcopy(self.ctx); bad_fn['function']['function_id']='other.c|C|other()'
        self.assertEqual(json.loads(make_messages(bad_fn,self.ctx['obligations'][:1],self.hits,oracles=self.reg)[1]['content'])['applicable_oracles'],[])
        bad_cfg=copy.deepcopy(self.ctx); bad_cfg['function']['configuration']='other flags'
        self.assertEqual(json.loads(make_messages(bad_cfg,self.ctx['obligations'][:1],self.hits,oracles=self.reg)[1]['content'])['applicable_oracles'],[])
        self.assertEqual(json.loads(make_messages(self.ctx,self.ctx['obligations'][:1],[],oracles=self.reg)[1]['content'])['applicable_oracles'],[])
    def test_exploratory_source_only_prompt_grounding(self):
        from phase2.context import make_messages
        batch=self.ctx['obligations'][:2]
        msgs=make_messages(self.ctx,batch,[],oracles=self.reg)
        sys_prompt=msgs[0]['content']
        payload=json.loads(msgs[1]['content'])
        self.assertEqual(payload['permitted_evidence_ids'],[self.ctx['source_id']])
        self.assertEqual(payload['current_batch_target_ids'],[t['id'] for t in batch])
        self.assertEqual(payload['applicable_oracles'],[])
        self.assertIn('permitted_evidence_ids',sys_prompt)
        self.assertIn('current_batch_target_ids',sys_prompt)
        self.assertIn('oracle_class="CHARACTERIZATION"',sys_prompt)
    def test_classification_mismatch_retry_feedback(self):
        bad_resp=copy.deepcopy(self.rs[0])
        bad_resp['cases']=[copy.deepcopy(self.rs[0]['cases'][1])]
        bad_resp['cases'][0]['oracle_class']='SPECIFIED'
        seen_feedback=[]
        class SpyModel(FixtureModel):
            def generate(self,m):
                seen_feedback.append(json.loads(m[1]['content'])['review_feedback'])
                return super().generate(m)
        run_function(self.row,self.s['phase1_export_sha256'],self.project,self.retriever,SpyModel([bad_resp,self.rs[0]],24000),self.reg,attempts=2,batch_size=3)
        self.assertTrue(any('CLASSIFICATION_MISMATCH (got SPECIFIED; permitted oracle_class: DERIVED)' in fb for fbs in seen_feedback[1:] for fb in fbs))
    def test_exploratory_unverified_characterization_does_not_retry(self):
        unver=copy.deepcopy(self.rs[0])
        unver['cases']=[copy.deepcopy(self.rs[0]['cases'][1])]
        c=unver['cases'][0]
        c['oracle_class']='CHARACTERIZATION'
        c['calls'][0]['arguments'][0]['value']['value']=101
        c['target_ids']=[t['id'] for t in self.ctx['obligations'][:3]]
        c['evidence_ids']=[self.ctx['source_id']]
        calls=[]
        class CountModel(FixtureModel):
            def generate(self,m):
                calls.append(1)
                return super().generate(m)
        res=run_function(self.row,self.s['phase1_export_sha256'],self.project,self.retriever,CountModel([unver],24000),self.reg,attempts=2,batch_size=3)
        # Only batch 0 should run once without retrying UNVERIFIED CHARACTERIZATION (remaining batch 1 is requirement target)
        batch0_attempts=[a for a in res['attempts'] if a['batch']==0]
        self.assertEqual(len(batch0_attempts),1)
        self.assertEqual(len(res['cases']),1)
    def test_value_schema_enforces_int_and_prompt_guides_multi_target(self):
        from phase2.contracts import VALUE_SCHEMA
        from phase2.context import make_messages
        int_branch=next(b for b in VALUE_SCHEMA['oneOf'] if b['properties']['kind'].get('const')=='int')
        self.assertEqual(int_branch['properties']['value'],{'type':'integer'})
        sys_prompt=make_messages(self.ctx,self.ctx['obligations'][:2],self.hits)[0]['content']
        self.assertIn('unquoted JSON integers',sys_prompt)
        self.assertIn('multiple relevant target IDs',sys_prompt)

class PipelineStoreTests(unittest.TestCase):
    def setUp(self):self.s,self.row,self.ctx,self.project,self.m,self.chunks,self.o,self.rs=load();self.retriever=Retriever(self.chunks);self.reg=OracleRegistry(self.o,self.project,self.chunks)
    def run_one(self,model=None):return run_function(self.row,self.s['phase1_export_sha256'],self.project,self.retriever,model or FixtureModel(self.rs,24000),self.reg,attempts=1,batch_size=3)
    def test_full_fixture(self):
        r=self.run_one();self.assertEqual(r['expectation_verified_count'],3);self.assertEqual(len(r['cases']),4);self.assertEqual(r['target_accounting']['not_planned'],[]);self.assertEqual(r['status'],'CANDIDATES_REVIEW_REQUIRED');self.assertTrue(any(c.get('correction') for c in r['cases']));self.assertTrue(any(c['expectation_check']['status']=='CONTRADICTED' for c in r['cases']))
    def test_budget_fail_closed(self):
        r=self.run_one(FixtureModel(self.rs,1024,256));self.assertFalse(r['cases']);self.assertTrue(any(q['reason']=='CONTEXT_BUDGET_EXCEEDED' for q in r['unresolved']))
    def test_incomplete_generation(self):
        class Bad(FixtureModel):
            def generate(self,m):return {'text':'{}','finish_reason':'length'}
        r=self.run_one(Bad(self.rs,24000));self.assertFalse(r['cases']);self.assertTrue(r['attempts'])
    def test_unapproved_expectations(self):
        self.reg=OracleRegistry({'version':'1.0','project':self.project,'rules':[]},self.project,self.chunks);r=self.run_one();self.assertEqual(r['expectation_verified_count'],0)
    def test_all_functions_accounted(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'run';snap={'model':{'backend':'FIXTURE_NOT_REAL_MODEL'}}
            with Store(p,snap) as st:
                result=run_selection(self.s,self.retriever,FixtureModel(self.rs,24000),self.reg,st,attempts=1);self.assertEqual(len(result['results']),len(self.s['rows']));st.verify()
            with Store(p,snap) as st:
                result2=run_selection(self.s,self.retriever,FixtureModel([],24000),self.reg,st,attempts=1);self.assertEqual(result2,result)
    def test_snapshot_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'run'
            with Store(p,{'a':1}):pass
            with self.assertRaises(ContractError):Store(p,{'a':2})
    def test_lock(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'run'
            with Store(p,{}) as st:
                with self.assertRaises(ContractError):Store(p,{})
    def test_tampered_result(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'run'
            with Store(p,{}) as st:
                st.save(0,{'status':'a'});st.db.execute("UPDATE results SET result='{}'");st.db.commit()
                with self.assertRaises(ContractError):st.verify()
    def test_tampered_event(self):
        with tempfile.TemporaryDirectory() as d:
            with Store(Path(d)/'run',{}) as st:
                st.event('X',{});st.db.execute("UPDATE events SET previous='bad'");st.db.commit()
                with self.assertRaises(ContractError):st.verify()
    def test_retrieval_gold(self):
        gold=read_json(FIXTURE/'retrieval_gold.json');r=retrieval_metrics(self.retriever,gold,self.project);self.assertEqual(r['recall_at_k'],1);self.assertEqual(r['no_answer_accuracy'],1)
    def test_case_gold_denominator(self):
        r=self.run_one();m=case_metrics({'results':[r]},read_json(FIXTURE/'case_gold.json'));self.assertEqual(m['gold_recall'],1);self.assertEqual(m['matched_expectation_accuracy'],.75);self.assertEqual(m['function_success_on_gold'],0)
    def test_missing_function_counts_failure(self):self.assertEqual(case_metrics({'results':[]},read_json(FIXTURE/'case_gold.json'))['function_success_on_gold'],0)
    def test_fixture_cannot_release(self):
        r={'snapshot':{'model':{'backend':'FIXTURE_NOT_REAL_MODEL'}},'results':[]};rv={'version':'1.0','run_sha256':identity(r),'reviewer':'x','approval_id':'x','decisions':[]}
        with self.assertRaises(ContractError):review_package(r,rv)

class LocalModelTests(unittest.TestCase):
    def test_reject_non_loopback(self):
        with self.assertRaises(ContractError):LocalLlama('http://example.com:80','q',Path('/no'), 'a'*64)
    def test_request_case_limit_schema(self):
        from phase2.contracts import RESPONSE_SCHEMA, response_schema
        self.assertEqual(response_schema(2)["properties"]["cases"]["maxItems"],2)
        self.assertEqual(response_schema(1)["properties"]["cases"]["maxItems"],1)
        self.assertNotIn("maxItems",RESPONSE_SCHEMA["properties"]["cases"])
        with self.assertRaises(ContractError): response_schema(0)

    def test_mock_loopback_api(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'model.gguf';p.write_bytes(b'FAKE TEST MODEL')
            class Handler(BaseHTTPRequestHandler):
                def log_message(self,*args):pass
                def send_obj(self,o):
                    data=canonical(o);self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(data)
                def do_GET(self):
                    if self.path=='/v1/models':self.send_obj({'data':[{'id':'q'}]})
                    elif self.path=='/props':self.send_obj({'default_generation_settings':{'n_ctx':4096},'model_path':str(p),'chat_template':'fixture','build_info':'MOCK'})
                    else:self.send_error(404)
                def do_POST(self):
                    payload=loads(self.rfile.read(int(self.headers['Content-Length'])))
                    if self.path=='/apply-template':self.send_obj({'prompt':'template'})
                    elif self.path=='/tokenize':self.send_obj({'tokens':[1,2,3]})
                    elif self.path=='/v1/chat/completions':
                        if payload["response_format"]["schema"]["properties"]["cases"]["maxItems"] != 2:
                            self.send_error(400); return
                        self.send_obj({'choices':[{'message':{'content':'{"cases":[],"unresolved":[]}'},'finish_reason':'stop'}]})
                    else:self.send_error(404)
            with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
                t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
                try:
                    m=LocalLlama(f'http://127.0.0.1:{server.server_port}','q',p,file_sha(p),max_cases=2);self.assertEqual(m.count([]),3);self.assertEqual(m.generate([])['finish_reason'],'stop')
                finally:server.shutdown();t.join()

class SourceVerificationTests(unittest.TestCase):
    def test_exact_utf8_body_bytes(self):
        from phase2.source_verify import verify_source
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src='int f(void) { /* α */ return 0; }\n';raw=src.encode();(root/'f.c').write_bytes(raw);a=raw.index(b'{');b=raw.index(b'}')+1
            f={'file':'f.c','source_metadata':{'file_sha256':sha(raw),'source_body':raw[a:b].decode(),'body_range':{'file':'f.c','availability':'available','start_offset':a,'end_offset':b}}}
            self.assertEqual(verify_source(f,root)['status'],'FILE_AND_BODY_BYTES_VERIFIED')
            f['source_metadata']['source_body']='{}'
            with self.assertRaises(ContractError):verify_source(f,root)
    def test_stale_file(self):
        from phase2.source_verify import verify_source
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'f.c').write_text('changed')
            with self.assertRaises(ContractError):verify_source({'file':'f.c','source_metadata':{'file_sha256':'a'*64}},root)
    def test_export_integrity(self):
        from phase2.store import verify_export
        with tempfile.TemporaryDirectory() as d:
            snap={'selection_counts':{'selected':1,'excluded':0,'unclassified':0}}
            with Store(Path(d)/'run',snap) as st:
                st.save(0,{'row_index':0,'selection':'selected','status':'x'});x=st.export();self.assertTrue(verify_export(x));x['results'][0]['status']='changed'
                with self.assertRaises(ContractError):verify_export(x)

class ExtraEngineeringTests(unittest.TestCase):
    def test_boundary_hints(self):
        from phase2.hints import boundary_hints
        _,_,ctx,*_=load();f=ctx['function'];f['branch_facts']=[{'fact_id':'x','condition':{'text':'10 <= a'}},{'fact_id':'y','condition':{'text':'b > 10 && a == 2'}}];h=boundary_hints(f);self.assertEqual(len(h),1);self.assertEqual(h[0]['operator'],'>=');self.assertEqual(h[0]['candidate_values'],[9,10,11])
    def test_vector_cache(self):
        from phase2.vector_cache import VectorCache
        with tempfile.TemporaryDirectory() as d:
            c=VectorCache(Path(d)/'cache');self.assertIsNone(c.get('key'));c.put('key',[1.0,0.0]);self.assertEqual(c.get('key'),[1.0,0.0]);c.db.execute("UPDATE vectors SET data='[]'");c.db.commit()
            with self.assertRaises(ContractError):c.get('key')
            c.close()
    def test_target_disposition_is_proposal(self):
        _,_,ctx,project,_,chunks,_,_=load();raw={'cases':[],'unresolved':[],'target_dispositions':[{'target_id':'general:negative','status':'NOT_APPLICABLE_PROPOSED','reason':'No negative domain in this fixture','evidence_ids':[chunks[0].evidence_id]}]};hits=Retriever(chunks).retrieve('sum',ctx['function'],project);self.assertEqual(validate_response(raw,ctx,ctx['obligations'],hits)[0],[])
        raw['target_dispositions'][0]['status']='APPROVED'
        with self.assertRaises(ContractError):validate_response(raw,ctx,ctx['obligations'],hits)

class OutputTests(unittest.TestCase):
    def test_formula_sanitization(self):
        from phase2.output import safe_cell
        self.assertEqual(safe_cell('=HYPERLINK("x")'), "'=HYPERLINK(\"x\")")
        self.assertEqual(safe_cell('  +abc'), "'  +abc")
    def test_actual_serializer_body_verification(self):
        from phase2.source_verify import verify_source
        _,_,ctx,*_=load();self.assertEqual(verify_source(ctx['function'],FIXTURE)['status'],'FILE_AND_BODY_BYTES_VERIFIED')
    def test_missing_real_source_verification_blocks(self):
        s,row,ctx,project,m,chunks,o,rs=load(); r=run_function(row,s['phase1_export_sha256'],project,Retriever(chunks),FixtureModel(rs,24000),OracleRegistry(o,project,chunks),source_verification={});self.assertEqual(r['status'],'SOURCE_REVIEW_REQUIRED')
    def test_synthetic_oracle_checked_metrics(self):
        s,row,ctx,project,m,chunks,o,rs=load(); r=run_function(row,s['phase1_export_sha256'],project,Retriever(chunks),FixtureModel(rs,24000),OracleRegistry(o,project,chunks),attempts=1);x=case_metrics({'results':[r]},read_json(FIXTURE/'case_gold.json'));self.assertEqual(x['oracle_checked_subset']['gold_recall'],1);self.assertEqual(x['oracle_checked_subset']['matched_expectation_accuracy'],1);self.assertEqual(x['wrong_matched_expectations'],1)

class StateOracleTests(unittest.TestCase):
    def make_rule(self):
        from phase2.oracles import validate_state_rule
        st={'op':'state','name':'balance'}; arg={'op':'arg','index':0}; new={'op':'next_state','name':'balance'}
        r={'oracle_class':'DERIVED','bounds':[-2147483648,2147483647],'setup':[{'target':'balance','value':{'kind':'int','value':10}}],'initial_state':{'balance':10},'transition_policy':'exclusive','transitions':[{'id':'withdraw','guard':op('and',op('ge',arg,con(0)),op('le',arg,st)),'updates':{'balance':op('sub',st,arg)},'observations':[{'kind':'return','target':'return','expression':con(0)},{'kind':'state','target':'balance','expression':new}]},{'id':'reject','guard':op('or',op('lt',arg,con(0)),op('gt',arg,st)),'updates':{},'observations':[{'kind':'return','target':'return','expression':con(-1)},{'kind':'state','target':'balance','expression':new}]}]}
        validate_state_rule(r);return r
    def case(self):
        return {'setup':[{'target':'balance','value':{'kind':'int','value':10}}],'calls':[{'arguments':[{'index':0,'value':{'kind':'int','value':n}}]} for n in (7,7,3)]}
    def test_state_sequence(self):
        from phase2.oracles import state_expectations
        expected=state_expectations(self.make_rule(),self.case());self.assertEqual([e['value']['value'] for e in expected],[0,3,-1,3,0,0])
    def test_state_isolation(self):
        from phase2.oracles import state_expectations
        r=self.make_rule();self.assertEqual(state_expectations(r,self.case()),state_expectations(r,self.case()));self.assertEqual(r['initial_state'],{'balance':10})
    def test_setup_mismatch(self):
        from phase2.oracles import state_expectations
        c=self.case();c['setup']=[];self.assertIsNone(state_expectations(self.make_rule(),c))
    def test_state_conflict(self):
        from phase2.oracles import state_expectations
        r=self.make_rule();r['transitions'][1]['guard']=con(1)
        with self.assertRaises(Undefined):state_expectations(r,self.case())
    def test_state_first_match(self):
        from phase2.oracles import state_expectations
        r=self.make_rule();r['transitions'][1]['guard']=con(1);r['transition_policy']='first_match';self.assertEqual(state_expectations(r,self.case())[0]['value']['value'],0)
    def test_no_transition(self):
        from phase2.oracles import state_expectations
        r=self.make_rule();r['transitions']=r['transitions'][:1]
        with self.assertRaises(Undefined):state_expectations(r,self.case())
