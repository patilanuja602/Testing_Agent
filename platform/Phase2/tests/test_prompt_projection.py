"""Regression checks for compact prompts and timeout containment."""
import copy
import json
import unittest
import tempfile
from pathlib import Path
from phase2.context import function_context, legacy_project_facts, make_messages, project_facts
from phase2.prompt_projection import compact_facts, expand_facts
from phase2.common import canonical, identity
from phase2.model import FixtureModel, InferenceTimeout
from phase2.pipeline import run_function, run_selection
from phase2.knowledge import Retriever
from phase2.oracles import OracleRegistry
from phase2.store import Store, verify_export
from test_engineering import load

class ProjectionTests(unittest.TestCase):
    def test_reversible_and_no_mutation(self):
        _, _, ctx, *_ = load()
        original=copy.deepcopy(ctx)
        facts=legacy_project_facts(ctx)
        self.assertEqual(expand_facts(project_facts(ctx)),facts)
        self.assertEqual(ctx,original)
        legacy=json.loads(make_messages(ctx,ctx["obligations"],[],legacy=True)[1]["content"])
        self.assertEqual(legacy["function"],facts)
        self.assertEqual(legacy["prompt_version"],"phase2-cases-0.2")

    def test_preserve_partial_unknown_false_null_absent_and_positive_flags(self):
        rows=[{"fact_id":str(i),"function_id":"f"*100,"availability":"available","reason":None,
               "is_compile_time":False,"condition":{"text":"x>0","is_macro_expanded":False}}
              for i in range(10)]
        rows[0].update(availability="partial",reason="missing macro",is_compile_time=True)
        rows[0]["condition"].update(is_macro_expanded=True,macro_provenance={"macro_name":"M"})
        rows[1].pop("reason")
        rows[2]["condition"]["text"]=None
        rows[3]["condition"].pop("text")
        original={"source_id":"s","facts":{"branch_facts":rows}}
        before=copy.deepcopy(original)
        packet=compact_facts(original)
        self.assertIn("fact_defaults",packet)
        self.assertLess(len(canonical(packet)),len(canonical(original)))
        self.assertEqual(expand_facts(packet),before)
        self.assertEqual(original,before)
        self.assertEqual(packet["facts"]["branch_facts"][0]["availability"],"partial")
        self.assertTrue(packet["facts"]["branch_facts"][0]["is_compile_time"])
        self.assertEqual(packet["facts"]["branch_facts"][0]["condition"]["macro_provenance"]["macro_name"],"M")

    def test_no_default_applies_to_missing_object(self):
        original={"source_id":"s","facts":{"branch_facts":[
            {"fact_id":str(i),"condition":({"availability":"available","reason":None,
                  "origin":"main_source","is_macro_expanded":False,"text":str(i)} if i!=0 else None)}
            for i in range(10)]}}
        packet=compact_facts(original)
        self.assertEqual(expand_facts(packet),original)
        self.assertIsNone(packet["facts"]["branch_facts"][0]["condition"])

    def test_keep_targets_evidence_and_output_contract(self):
        _,_,ctx,_,_,chunks,_,_=load()
        hits=[{"evidence":chunks[0].packet()}]
        a=json.loads(make_messages(ctx,ctx["obligations"],hits,["retry"],legacy=True)[1]["content"])
        b=json.loads(make_messages(ctx,ctx["obligations"],hits,["retry"])[1]["content"])
        self.assertEqual(expand_facts(b.pop("function")),a.pop("function"))
        a.pop("prompt_version"); b.pop("prompt_version")
        self.assertEqual(a,b)

class TimeoutTests(unittest.TestCase):
    class TimeoutModel(FixtureModel):
        def __init__(self):
            super().__init__([],context_size=100000,max_output=1200)
            self.count_calls=0;self.generations=0
        def count(self,messages):
            self.count_calls+=1
            return 1000
        def generate(self,messages):
            self.generations+=1
            raise InferenceTimeout("local inference request failed: TimeoutError")

    def test_timeout_no_retry_and_targets_accounted(self):
        s,row,ctx,project,manifest,chunks,om,_=load()
        model=self.TimeoutModel()
        result=run_function(row,s["phase1_export_sha256"],project,Retriever(chunks),model,
                            OracleRegistry(om,project,chunks),batch_size=1,attempts=3)
        self.assertEqual(model.generations,1)
        self.assertEqual(model.count_calls,1)
        self.assertEqual(result["dispatch_halted"],"MODEL_REQUEST_TIMEOUT")
        self.assertEqual(set(result["target_accounting"]["not_planned"]),
                         {t["id"] for t in result["intent_targets"]})
        self.assertEqual({tid for u in result["unresolved"] for tid in u.get("target_ids",[])},
                         {t["id"] for t in result["intent_targets"]})

    def test_timeout_defers_subsequent_rows_with_valid_export(self):
        s,row,ctx,project,manifest,chunks,om,_=load()
        row2=copy.deepcopy(row);row2["row_index"]=1
        s["rows"].append(row2)
        model=self.TimeoutModel()
        with tempfile.TemporaryDirectory() as tmp:
            with Store(Path(tmp)/"run.sqlite",{"selection_counts":{"selected":2,"excluded":0,"unclassified":0}}) as store:
                export=run_selection(s,Retriever(chunks),model,OracleRegistry(om,project,chunks),store)
                self.assertEqual(model.generations,1)
                self.assertEqual(export["results"][1]["status"],"DEFERRED_MODEL_TIMEOUT")
                self.assertTrue(verify_export(export))
