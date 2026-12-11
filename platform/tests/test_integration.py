"""Integration tests. No real model, actual Clang parse or client execution in the test server."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime
from copy import deepcopy
from unittest.mock import patch
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from threading import Thread
from integration.paths import ROOT,P1,create_job,save_new_bytes,verify_job,selection_dir
from integration import workflow
from integration.knowledge_admin import initialize,draft_document,validate_manifest
from integration.reports import export_xlsx
from integration.benchmark import compare_cases,compare_retrieval
from integration.model_server import server_command
from phase2.common import ContractError,read_json,write_new,file_sha,identity
from phase2.knowledge import load_corpus
from phase2.source_verify import verify_selection
from phase2.store import verify_export
from phase2.context import function_context

FIX=ROOT/'Phase2/examples/synthetic'

class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
    def job(self):
        j=create_job(self.root/'runs');save_new_bytes(j/'sources/bounded_add.c',(FIX/'bounded_add.c').read_bytes());save_new_bytes(j/'phase1_export.json',(FIX/'phase1_export.json').read_bytes())
        write_new(j/'analysis_manifest.json',{'version':'1.0','report_sha256':file_sha(j/'phase1_export.json'),'files':{'bounded_add.c':file_sha(j/'sources/bounded_add.c')}})
        return j
    def test_selection_and_byte_verification(self):
        j=self.job();s=workflow.select(j);self.assertEqual(s['counts']['selected'],1);self.assertEqual(workflow.select(j,'gt',1)['counts']['selected'],0);self.assertEqual(workflow.select(j,'ge',1)['counts']['selected'],1)
        self.assertEqual(verify_selection(s,j/'sources')['0']['status'],'FILE_AND_BODY_BYTES_VERIFIED')
    def test_source_tamper(self):
        j=self.job();(j/'sources/bounded_add.c').write_text('changed')
        with self.assertRaises(ContractError):verify_job(j)
    def test_export_tamper(self):
        j=self.job();(j/'phase1_export.json').write_text('{}')
        with self.assertRaises(ContractError):verify_job(j)
    def test_extra_source_file(self):
        j=self.job();(j/'sources/extra.h').write_text('')
        with self.assertRaises(ContractError):verify_job(j)
    def test_selection_dir_rejects_invalid(self):
        with self.assertRaises(ContractError):selection_dir(self.root,'../../x',None)
        with self.assertRaises(ContractError):selection_dir(self.root,'gt',True)
    def test_empty_knowledge(self):
        k=self.root/'knowledge';initialize(k,'demo')
        result=validate_manifest(k,k/'corpus.json',k/'oracles.json');self.assertEqual(result['documents'],0);self.assertEqual(result['chunks'],0)
    def test_init_does_not_overwrite(self):
        k=self.root/'knowledge';initialize(k,'demo')
        with self.assertRaises(FileExistsError):initialize(k,'other')
        self.assertEqual(read_json(k/'corpus.json')['project'],'demo')
    def test_draft_is_not_runtime_approval(self):
        k=self.root/'knowledge';initialize(k,'demo');src=self.root/'doc.md';src.write_text('# Rule\nText here.\n')
        p=draft_document(k,src,'TEST-01',authorization='TEST ONLY');d=read_json(p)
        self.assertEqual(d['document']['status'],'DRAFT');self.assertEqual(read_json(k/'corpus.json')['documents'],[])
        self.assertTrue(d['extraction_report']['proposed_sections'])
    def test_excluded_quarantine_rejected(self):
        k=self.root/'knowledge';initialize(k,'demo');src=ROOT/'knowledge_base/quarantine/01_CPP_Language/glibc_error_reporting.html'
        with self.assertRaises(ContractError):draft_document(k,src,'RAG-01-03',authorization='test',remediation='test')
    def test_conditional_quarantine_needs_remediation(self):
        k=self.root/'knowledge';initialize(k,'demo');src=ROOT/'knowledge_base/quarantine/01_CPP_Language/CppCoreGuidelines.md'
        with self.assertRaises(ContractError):draft_document(k,src,'RAG-01-02',authorization='test')
    def test_fixture_manifest_not_approved(self):
        with self.assertRaises(ContractError):validate_manifest(FIX,FIX/'corpus.json',FIX/'oracles.json')
    def test_model_template_blocks(self):
        j=self.job();k=self.root/'knowledge';initialize(k,'SYNTHETIC_PHASE2_DEMO');p=workflow.preflight(j,k,k/'config.json');self.assertEqual(p['model_status'],'BLOCKED')
        with self.assertRaises(ContractError):workflow.generate(j,k,k/'config.json',exploratory=True)
    def test_lexical_benchmark(self):
        r=compare_retrieval(FIX,FIX/'config.json',FIX/'retrieval_gold.json','SYNTHETIC_PHASE2_DEMO',modes=['lexical'])
        self.assertEqual(r['results'][0]['metrics']['recall_at_k'],1.0)
    def test_xlsx_safe_text_and_truncation(self):
        from openpyxl import load_workbook
        p=self.root/'cases.csv';p.write_text('header,other\n=2+2,'+'a'*33000+'\n');out=self.root/'cases.xlsx';export_xlsx(p,out)
        wb=load_workbook(out);self.assertEqual(wb['Test Cases']['A2'].data_type,'s');self.assertIn('TRUNCATED',wb['Test Cases']['B2'].value);wb.close()
    def test_frozen_serializer_and_staging(self):
        # Real Phase 1 staging/serializer, deliberately constructed result instead of a real AST parse.
        sys.path.insert(0,str(P1))
        from config import load_limits
        from services.source_upload import stage_uploads,UploadedItem
        from services.report_generator import build_json
        from models.analysis_result import AnalysisRun,FunctionResult,ThresholdConfig,SourceMetadata,SourceRangeInfo,ReturnTypeInfo,ParameterInfo,MetadataAvailability,FileResult,AnalysisStatus
        src=b'int f(int a){return a;}\n';staged=stage_uploads([UploadedItem('f.c',src)],load_limits())
        try:
            f=staged.files[0];self.assertEqual(f.disk_path.read_bytes(),src)
            av=MetadataAvailability.AVAILABLE;start=src.index(b'{');end=src.index(b'}')+1
            fun=FunctionResult(file=f.display_path,function='f',ccn=1,language='C',engine='SERIALIZER_TEST_NOT_AST',signature='f(int)',function_id='f.c|C|f(int)',configuration='C11',parameters=1,kind='function',parameters_info=[ParameterInfo(0,'a','int',canonical_type='int')],parameters_availability=av,return_type_info=ReturnTypeInfo('int','int',availability=av),source_metadata=SourceMetadata(file_sha256=file_sha(f.disk_path),body_range=SourceRangeInfo(file=f.display_path,start_offset=start,end_offset=end,availability=av),source_body=src[start:end].decode(),has_body=True,body_availability=av,sha256_availability=av))
            run=AnalysisRun('serializer-test','source','SERIALIZER_TEST_NOT_AST','test',datetime.now(),['C'],1,[FileResult('f.c','C',AnalysisStatus.SUCCESS,1)], [fun]);raw=build_json(run,ThresholdConfig(3));j=create_job(self.root/'runs');save_new_bytes(j/'sources/f.c',src);save_new_bytes(j/'phase1_export.json',raw);write_new(j/'analysis_manifest.json',{'version':'1.0','report_sha256':file_sha(j/'phase1_export.json'),'files':{'f.c':file_sha(j/'sources/f.c')}})
            sel=workflow.select(j);self.assertEqual(sel['counts']['ready_for_context'],1);self.assertEqual(verify_selection(sel,j/'sources')['0']['status'],'FILE_AND_BODY_BYTES_VERIFIED');self.assertEqual(sel['phase1_report_metadata']['engine'],'SERIALIZER_TEST_NOT_AST')
        finally:staged.cleanup();sys.path.remove(str(P1))
    def test_unsigned_oracle_rollover(self):
        from phase2.oracles import evaluate
        def const(x):return {"op":"const","value":x}
        self.assertEqual(evaluate({"op":"uint_add","width":8,"left":const(255),"right":const(1)},[],[0,255]),0)
        self.assertEqual(evaluate({"op":"uint_xor","width":8,"left":const(0xAA),"right":const(0x0F)},[],[0,255]),0xA5)
        self.assertEqual(evaluate({"op":"uint_not","width":8,"value":const(0)},[],[0,255]),255)
    def test_unsigned_oracle_invalid_shift_and_width(self):
        from phase2.oracles import evaluate,Undefined
        def const(x):return {"op":"const","value":x}
        with self.assertRaises(Undefined):evaluate({"op":"uint_shl","width":8,"left":const(1),"right":const(8)},[],[0,255])
        with self.assertRaises(Undefined):evaluate({"op":"uint_add","width":4,"left":const(16),"right":const(1)},[],[0,255])
    def test_prepare_pilot_contract_without_clang(self):
        # Test pilot preparation logic with explicitly synthetic analysis, not actual parser execution.
        from integration.pilot import prepare,PROJECT
        def synthetic_analyze(job,*args,**kwargs):
            raw=read_json(FIX/'phase1_export.json');raw['project_name']=PROJECT
            write_new(job/'phase1_export.json',raw);save_new_bytes(job/'sources/bounded_add.c',(FIX/'bounded_add.c').read_bytes())
            write_new(job/'analysis_manifest.json',{'version':'1.0','report_sha256':file_sha(job/'phase1_export.json'),'files':{'bounded_add.c':file_sha(job/'sources/bounded_add.c')}})
        with patch('integration.pilot.analyze_job',side_effect=synthetic_analyze):r=prepare(self.root/'pilot','TEST ONLY')
        kn=Path(r['knowledge']);v=validate_manifest(kn,kn/'corpus.json',kn/'oracles.json');self.assertEqual(v['oracle_rules'],1);self.assertEqual(v['project'],PROJECT)
        self.assertEqual(read_json(kn/'case_gold.json')['functions'][0]['function_id'],'bounded_add.c|C|bounded_add(int, int)')
    def test_analyze_adapter_stages_serializes_and_cleans(self):
        # Entire adapter, genuine original staging/serialization, simulated analyzer result only.
        import types,zipfile
        sys.path.insert(0,str(P1))
        from models.analysis_result import AnalysisRun,FunctionResult,SourceMetadata,SourceRangeInfo,ReturnTypeInfo,ParameterInfo,MetadataAvailability,FileResult,AnalysisStatus
        from integration.analyze import analyze_job
        av=MetadataAvailability.AVAILABLE; captured=[]
        def fake_run(staged,**kw):
            captured.append(staged.workspace)
            f=next(x for x in staged.files if x.display_path=='src/f.c');raw=f.disk_path.read_bytes();start=raw.index(b'{');end=raw.index(b'}')+1
            fun=FunctionResult(file=f.display_path,function='f',ccn=1,language='C',engine='TEST_ADAPTER_NOT_AST',signature='f(int)',function_id='src/f.c|C|f(int)',configuration='C11',parameters=1,kind='function',parameters_info=[ParameterInfo(0,'a','int',canonical_type='int')],parameters_availability=av,return_type_info=ReturnTypeInfo('int','int',availability=av),source_metadata=SourceMetadata(file_sha256=file_sha(f.disk_path),body_range=SourceRangeInfo(file=f.display_path,start_offset=start,end_offset=end,availability=av),source_body=raw[start:end].decode(),has_body=True,body_availability=av,sha256_availability=av))
            return AnalysisRun(kw['project_name'],'source','TEST_ADAPTER_NOT_AST','test',datetime.now(),['C'],1,[FileResult(f.display_path,'C',AnalysisStatus.SUCCESS,1)],[fun])
        module=types.ModuleType('services.project_processor');module.run_source_analysis=fake_run
        src=self.root/'project.zip'
        with zipfile.ZipFile(src,'w') as z:z.writestr('src/f.c','int f(int a){return a;}\n')
        j=create_job(self.root/'runs')
        try:
            with patch.dict(sys.modules,{'services.project_processor':module}):m=analyze_job(j,[src],'adapter-test',['C'])
            self.assertEqual(m['function_count'],1);self.assertTrue((j/'phase1_report.xlsx').is_file());self.assertFalse(captured[0].exists());self.assertEqual(verify_selection(workflow.select(j),j/'sources')['0']['status'],'FILE_AND_BODY_BYTES_VERIFIED')
        finally:
            while str(P1) in sys.path:sys.path.remove(str(P1))
    def test_configure_model_new_file_and_trusted_digest(self):
        from integration.configure import model_config
        k=self.root/'kn';initialize(k,'demo');g=self.root/'demo.gguf';g.write_bytes(b'GGUF TEST HEADER ONLY');out=k/'local.json'
        with self.assertRaises(ContractError):model_config(k/'config.json',out,g,'TEST ONLY','0'*64)
        r=model_config(k/'config.json',out,g,'TEST ONLY',file_sha(g));self.assertTrue(r['trusted_expected_hash_checked']);self.assertEqual(read_json(out)['model']['gguf_sha256'],file_sha(g));self.assertEqual(read_json(k/'config.json')['model']['gguf_path'],'/REPLACE_WITH_ABSOLUTE_PATH/model.gguf')
    def test_configure_embedding_snapshot(self):
        from integration.configure import embedding_config
        k=self.root/'kn';initialize(k,'demo');d=self.root/'emb';d.mkdir();(d/'model.safetensors').write_bytes(b'MOCK HEADER ONLY');r=embedding_config(k/'config.json',k/'hybrid.json',d,'cpu',0.1,None);self.assertEqual(read_json(k/'hybrid.json')['dense']['snapshot_sha256'],r['model_snapshot_sha256']);self.assertEqual(read_json(k/'hybrid.json')['retrieval_mode'],'hybrid')
    def test_loopback_protocol_and_generation_resume(self):
        j=self.job();kn=self.root/'kn';initialize(kn,'SYNTHETIC_PHASE2_DEMO')
        # A clearly labeled MOCK server; fake weights never shipped or used as real inference.
        (kn/'requirements.md').write_bytes((FIX/'requirements.md').read_bytes());doc=deepcopy(read_json(FIX/'corpus.json'));doc['documents'][0]['approval_id']='MOCK-TEST-ONLY';doc['documents'][0]['reviewer']='MOCK TEST'
        old=load_corpus(FIX,read_json(FIX/'corpus.json'),project='SYNTHETIC_PHASE2_DEMO')[0].evidence_id
        eid=load_corpus(kn,doc,project='SYNTHETIC_PHASE2_DEMO')[0].evidence_id
        (kn/'corpus.json').write_text(json.dumps(doc));om=json.loads((FIX/'oracles.json').read_text().replace(old,eid).replace('FIXTURE-ONLY','MOCK-TEST-ONLY'));(kn/'oracles.json').write_text(json.dumps(om));resp=json.loads((FIX/'responses.json').read_text().replace(old,eid))
        gguf=self.root/'mock.gguf';gguf.write_bytes(b'MOCK TEST ONLY NOT MODEL WEIGHTS');counter={'calls':0}
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def send_json(self,value):
                data=json.dumps(value).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
            def do_GET(self):
                if self.path=='/v1/models':return self.send_json({'data':[{'id':'mock'}]})
                if self.path=='/props':return self.send_json({'default_generation_settings':{'n_ctx':24000},'model_path':str(gguf),'chat_template':'mock','build_info':'MOCK_TEST_ONLY'})
                self.send_error(404)
            def do_POST(self):
                value=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if self.path=='/apply-template':return self.send_json({'prompt':json.dumps(value['messages'])})
                if self.path=='/tokenize':return self.send_json({'tokens':[1]*100})
                if self.path=='/v1/chat/completions':
                    i=counter['calls'];counter['calls']+=1
                    return self.send_json({'choices':[{'message':{'content':json.dumps(resp[i])},'finish_reason':'stop'}]})
                self.send_error(404)
        with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
            thread=Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                cfg=read_json(FIX/'config.json');cfg['model']={'backend':'llama.cpp','url':f'http://127.0.0.1:{server.server_port}','alias':'mock','gguf_path':str(gguf),'gguf_sha256':file_sha(gguf),'context_size':24000,'max_output':1500,'timeout':10,'seed':42,'operator_attestation':'MOCK TEST NOT REAL MODEL'};(kn/'config.json').write_text(json.dumps(cfg))
                d=workflow.generate(j,kn,kn/'config.json');r=read_json(d/'run.json');verify_export(r);self.assertEqual(r['snapshot']['model']['server_build'],'MOCK_TEST_ONLY');self.assertEqual(r['results'][0]['expectation_verified_count'],3);self.assertTrue((d/'test_cases.xlsx').exists());before=counter['calls'];self.assertEqual(workflow.generate(j,kn,kn/'config.json',resume=True),d);self.assertEqual(counter['calls'],before)
            finally:server.shutdown();thread.join()

if __name__=='__main__':unittest.main()
