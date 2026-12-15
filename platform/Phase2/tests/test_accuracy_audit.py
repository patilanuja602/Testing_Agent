import copy
import unittest
from test_engineering import load
from phase2.common import read_json
from phase2.knowledge import Retriever
from phase2.oracles import OracleRegistry
from phase2.model import FixtureModel
from phase2.pipeline import run_function
from phase2.contracts import validate_response
from phase2.benchmark import generation_audit
from test_engineering import FIXTURE

class AccuracyAuditTests(unittest.TestCase):
    def setUp(self):
        self.s,self.row,self.ctx,self.project,self.m,self.chunks,self.o,self.rs=load()
        self.ret=Retriever(self.chunks)
        self.reg=OracleRegistry(self.o,self.project,self.chunks)

    def run_fixture(self):
        return run_function(self.row,self.s['phase1_export_sha256'],self.project,self.ret,FixtureModel(self.rs,24000),self.reg,attempts=1)

    def test_correction_not_conflict(self):
        r=self.run_fixture()
        originals=[c for c in r['cases'] if c.get('superseded_by')]
        self.assertEqual(len(originals),1)
        corrected=next(c for c in r['cases'] if c['case_id']==originals[0]['superseded_by'])
        self.assertNotIn('conflicting_candidate_ids',corrected)
        self.assertIn(corrected['case_id'],r['recommended_case_ids'])
        self.assertNotIn(originals[0]['case_id'],r['recommended_case_ids'])

    def test_unknown_input_not_concrete_test(self):
        raw=copy.deepcopy(self.rs[0])
        raw['cases'][0]['calls'][0]['arguments'][0]['value']={'kind':'unknown','value':None}
        hits=self.ret.retrieve('sum',self.ctx['function'],self.project)
        accepted,errors,_=validate_response(raw,self.ctx,self.ctx['obligations'],hits)
        self.assertEqual(len(accepted),2)
        self.assertIn('unknown argument',errors[0]['error'])

    def test_raw_and_final_metrics_separated(self):
        r=self.run_fixture()
        a=generation_audit({'results':[r]},read_json(FIXTURE/'case_gold.json'))
        self.assertLess(a['raw_model']['matched_expectation_accuracy'],1)
        self.assertEqual(a['final_active_candidates']['matched_expectation_accuracy'],1)
        self.assertEqual(a['historical_all_proposals']['matched_expectation_accuracy'],.75)
        self.assertGreater(a['inference']['timed_requests'],0)

    def test_no_raw_responses_not_accuracy(self):
        a=generation_audit({'results':[]},read_json(FIXTURE/'case_gold.json'))
        self.assertIsNone(a['raw_model']['matched_expectation_accuracy'])
        self.assertEqual(a['raw_model']['gold_recall'],0)

    def test_complementary_retry_does_not_repeat_completed_targets(self):
        first=copy.deepcopy(self.rs[0]);first['cases']=first['cases'][:1]
        second=copy.deepcopy(self.rs[0]);second['cases']=second['cases'][1:]
        model=FixtureModel([first,second,copy.deepcopy(self.rs[1])],24000)
        r=run_function(self.row,self.s['phase1_export_sha256'],self.project,self.ret,model,self.reg,attempts=3)
        self.assertEqual(len([a for a in r['attempts'] if a['batch']==0]),2)
        self.assertEqual(r['target_accounting']['not_planned'],[])

    def test_null_output_observation_is_invalid(self):
        ctx=copy.deepcopy(self.ctx)
        ctx['function']['parameters_info'][0].update(is_pointer=True,canonical_type='int *')
        raw=copy.deepcopy(self.rs[0]);raw['cases']=raw['cases'][:1]
        c=raw['cases'][0];c['calls'][0]['arguments'][0]['value']={'kind':'null','value':None}
        c['expected']=[{'step':0,'kind':'out_parameter','target':'param:0','value':{'kind':'int','value':9}}]
        hits=self.ret.retrieve('sum',ctx['function'],self.project)
        accepted,errors,_=validate_response(raw,ctx,ctx['obligations'],hits)
        self.assertEqual(accepted,[])
        self.assertIn('null argument',errors[0]['error'])
