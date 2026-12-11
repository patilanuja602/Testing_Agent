"""Read-only preflight and adaptive prompt budget regression cases."""
import copy
import tempfile
import unittest
from pathlib import Path
from phase2.common import read_json, identity
from phase2.preflight import readiness
from phase2.knowledge import Retriever
from phase2.oracles import OracleRegistry
from phase2.pipeline import run_function
from phase2.model import FixtureModel
from test_engineering import load, FIXTURE

class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.s,self.row,self.ctx,self.project,self.manifest,self.chunks,self.om,self.responses=load()
        self.cfg=read_json(FIXTURE/'config.json')
    def run_preflight(self,root=FIXTURE, chunks=None, om=None, cfg=None, fixture=True):
        chunks=self.chunks if chunks is None else chunks
        om=self.om if om is None else om
        return readiness(self.s,root,Retriever(chunks),OracleRegistry(om,self.project,chunks),cfg or self.cfg,fixture=fixture)
    def test_ready_fixture_not_approval(self):
        r=self.run_preflight();self.assertEqual(r['state_counts'],{'READY_FOR_MODEL_PROBE':1});self.assertIn('SYNTHETIC_FIXTURE_NOT_REAL_RELEASE',r['blockers']);self.assertEqual(r['model_status'],'NOT_PROBED')
    def test_no_requirements_and_no_oracles(self):
        r=self.run_preflight(chunks=[],om={'version':'1.0','project':self.project,'rules':[]});self.assertEqual(r['state_counts'],{'EVIDENCE_GAPS':1});self.assertIn('NO_APPROVED_PROJECT_REQUIREMENTS',r['rows'][0]['reasons']);self.assertIn('NO_SNAPSHOT_MATCHED_INDEPENDENT_ORACLE',r['rows'][0]['reasons'])
    def test_missing_source(self):
        with tempfile.TemporaryDirectory() as d:
            r=self.run_preflight(Path(d));self.assertEqual(r['state_counts'],{'BLOCKED_SOURCE_BYTES':1})
    def test_stale_oracle_snapshot(self):
        o=copy.deepcopy(self.om);o['rules'][0]['function_snapshot_sha256']='0'*64
        r=self.run_preflight(om=o);self.assertEqual(r['state_counts'],{'EVIDENCE_GAPS':1})
    def test_invalid_model_file(self):
        cfg=copy.deepcopy(self.cfg);cfg['model']={'backend':'llama.cpp','gguf_path':'/missing/model.gguf','gguf_sha256':'0'*64,'operator_attestation':'approved-test'}
        r=self.run_preflight(cfg=cfg,fixture=False);self.assertEqual(r['model_status'],'BLOCKED')
    def test_no_selected_functions(self):
        self.s['rows'][0].update(selection='excluded',readiness='not_selected');self.s['counts'].update(selected=0,excluded=1,ready_for_context=0)
        r=self.run_preflight();self.assertIn('NO_SELECTED_FUNCTIONS',r['blockers'])
    def test_source_scope_skipped(self):
        self.s['phase1_report_metadata']['skipped']=['unparsed.c'];r=self.run_preflight();self.assertIn('PHASE1_SOURCE_SCOPE_INCOMPLETE_OR_SKIPPED',r['blockers'])
    def test_preflight_does_not_mutate(self):
        before=identity(self.s);self.run_preflight();self.assertEqual(before,identity(self.s))

class AdaptiveBudgetTests(unittest.TestCase):
    def test_splits_large_batches_preserving_targets(self):
        s,row,ctx,project,manifest,chunks,om,responses=load()
        import json
        class SplitModel(FixtureModel):
            def count(self,messages):
                n=len(json.loads(messages[1]['content'])['targets'])
                return 5000 if n>1 else 500
            def generate(self,messages):
                return {'text':'{"cases":[],"unresolved":[]}', 'finish_reason':'stop','usage':{}}
        model=SplitModel([],context_size=4096,max_output=1000)
        result=run_function(row,s['phase1_export_sha256'],project,Retriever(chunks),model,OracleRegistry(om,project,chunks),attempts=1)
        self.assertTrue(any(a.get('status')=='SPLIT_CONTEXT_BUDGET' for a in result['attempts']))
        sent={t for a in result['attempts'] if 'prompt_tokens' in a for t in a['target_ids']}
        self.assertEqual(sent,{t['id'] for t in result['intent_targets']})
        self.assertFalse(any(x.get('reason')=='CONTEXT_BUDGET_EXCEEDED' for x in result['unresolved']))
