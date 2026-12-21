"""Regression cases for the GPU benchmark's Phase 2 failures."""
import copy
import unittest

from phase2.common import ContractError
from phase2.context import make_messages
from phase2.contracts import check_argument, validate_response
from phase2.pipeline import run_function
from phase2.model import FixtureModel
from phase2.knowledge import Retriever
from phase2.oracles import OracleRegistry
from test_engineering import load


class GPUContractTests(unittest.TestCase):
    def test_const_string_reference_uses_initialized_text(self):
        meta = {"canonical_type": "const std::basic_string<char> &",
                "is_lvalue_reference": True}
        arg = {"kind": "object_ref", "value": "topic"}
        check_argument(arg, meta, {"topic": {"kind": "text", "value": "a/b"}})
        with self.assertRaisesRegex(ContractError, "initialized fixture"):
            check_argument(arg, meta, {})
        with self.assertRaisesRegex(ContractError, "text fixture"):
            check_argument(arg, meta, {"topic": {"kind": "bytes", "value": [65]}})

    def test_byte_pointer_rejects_integer_replay(self):
        meta = {"canonical_type": "unsigned char *", "is_pointer": True}
        with self.assertRaisesRegex(ContractError, "pointer/array"):
            check_argument({"kind": "int", "value": 10}, meta, {})
        check_argument({"kind": "object_ref", "value": "buffer"}, meta,
                       {"buffer": {"kind": "bytes", "value": [0] * 8}})

    def test_struct_value_rejects_integer_and_null(self):
        meta = {"canonical_type": "struct UA_String"}
        for value in ({"kind": "int", "value": 0}, {"kind": "null", "value": None}):
            with self.assertRaisesRegex(ContractError, "aggregate value"):
                check_argument(value, meta, {})

    def test_setup_binds_a_real_candidate(self):
        _, _, ctx, _, _, _, _, responses = load()
        ctx = copy.deepcopy(ctx)
        ctx["function"]["parameters_info"][0].update(
            canonical_type="unsigned char *", is_pointer=True)
        case = copy.deepcopy(responses[0]["cases"][0])
        case["setup"] = [{"target": "fixture:buffer",
                          "value": {"kind": "bytes", "value": [0] * 8}}]
        case["calls"][0]["arguments"][0]["value"] = {
            "kind": "object_ref", "value": "buffer"}
        case.update(evidence_ids=[ctx["source_id"]], oracle_class="CHARACTERIZATION")
        accepted, errors, _ = validate_response({"cases": [case], "unresolved": []},
                                                ctx, ctx["obligations"], [])
        self.assertEqual(errors, [])
        self.assertEqual(len(accepted), 1)

    def test_context_fallback_recounts_before_dispatch(self):
        selection, row, ctx, project, _, chunks, oracle, responses = load()
        class BudgetModel(FixtureModel):
            def count(self, messages):
                if '"projection":"target_focused"' in messages[1]["content"]:
                    return 1000
                return 9000

        model = BudgetModel(responses, 8192)
        result = run_function(row, selection["phase1_export_sha256"], project,
                              Retriever(chunks), model, OracleRegistry(oracle, project, chunks),
                              attempts=1)
        self.assertTrue(result["cases"])
        self.assertTrue(all(a["prompt_projection"] == "target_focused" for a in result["attempts"]))
        focused = make_messages(ctx, ctx["obligations"], [], focused=True)[1]["content"]
        import json
        self.assertEqual(json.loads(focused)["function"]["facts"]["source_metadata"]["source_body"],
                         ctx["function"]["source_metadata"]["source_body"])
