"""Tests for the second GPU evaluation's concrete input/output failures."""
import unittest
from phase2.common import ContractError, canonical
from phase2.contracts import (
    check_byte_write, normalize_inline_fixtures, response_schema,
    scoped_response_schema, value_check, is_string_vector,
)


def arg(index, kind, value):
    return {"index": index, "value": {"kind": kind, "value": value}}


class CallShapeTests(unittest.TestCase):
    def test_empty_string_is_data_and_normalizes_without_mutating_raw(self):
        raw = {"setup": [], "calls": [{"arguments": [arg(0, "text", "")]}]}
        meta = {"canonical_type": "const std::basic_string<char> &", "is_lvalue_reference": True}
        case = normalize_inline_fixtures(raw, [meta], False)
        self.assertEqual(raw["calls"][0]["arguments"][0], arg(0, "text", ""))
        self.assertEqual(case["setup"][0]["value"], {"kind": "text", "value": ""})
        self.assertEqual(case["calls"][0]["arguments"][0], arg(0, "object_ref", "literal_0_0"))

    def test_ordered_string_list_allows_empty_tokens_and_empty_vector(self):
        for values in ([], ["a", "", "b"]):
            value_check({"kind": "text_list", "value": values})
        with self.assertRaises(ContractError):
            value_check({"kind": "text_list", "value": [1]})
        self.assertTrue(is_string_vector({"canonical_type": "std::vector<std::basic_string<char>>"}))

    def test_fixed_arity_and_void_apply_only_to_scoped_schema(self):
        payload = {"prompt_version": "test", "current_batch_target_ids": ["t"],
                   "permitted_evidence_ids": ["s"], "call_shape": {"arity": 0, "returns_void": True}}
        base = response_schema(3)
        scoped = scoped_response_schema(base, [{"role":"system","content":""},
                                               {"role":"user","content":canonical(payload).decode()}])
        props = scoped["properties"]["cases"]["items"]["properties"]
        args = props["calls"]["items"]["properties"]["arguments"]
        self.assertEqual((args["minItems"], args["maxItems"]), (0, 0))
        self.assertNotIn("return", props["expected"]["items"]["properties"]["kind"]["enum"])

    def test_eight_write_bound_refuses_short_buffer_without_mutating_it(self):
        call = {"arguments": [arg(0, "object_ref", "buf"), arg(1, "int", 3), arg(2, "int", 255)]}
        fixtures = {"buf": {"kind": "bytes", "value": [0] * 8}}
        with self.assertRaisesRegex(ContractError, "at least 11 bytes"):
            check_byte_write(call, fixtures)
        self.assertEqual(len(fixtures["buf"]["value"]), 8)
        fixtures["buf"]["value"] = [0] * 11
        check_byte_write(call, fixtures)
        call["arguments"][2] = arg(2, "int", 256)
        with self.assertRaisesRegex(ContractError, "one byte"):
            check_byte_write(call, fixtures)

    def test_buffer_normalization_does_not_extend_unknown_or_multicall_objects(self):
        case = {"setup": [], "calls": [{"arguments": [arg(0, "bytes", [0])]}]}
        meta = {"canonical_type": "unsigned char *", "is_pointer": True}
        self.assertEqual(normalize_inline_fixtures(case, [meta], False), case)
        case["calls"] *= 2
        self.assertEqual(normalize_inline_fixtures(case, [meta], True), case)

    def test_scalar_byte_normalization_is_scoped_and_lossless(self):
        params = [{}, {}, {}]
        raw = {"setup": [], "calls": [{"arguments": [arg(2, "bytes", [128])]}]}
        changed = normalize_inline_fixtures(raw, params, True)
        self.assertEqual(changed["calls"][0]["arguments"][0], arg(2, "int", 128))
        self.assertEqual(normalize_inline_fixtures(raw, params, False), raw)
        self.assertEqual(raw["calls"][0]["arguments"][0], arg(2, "bytes", [128]))

    def test_reviewed_topic_split_requires_both_empty_parts(self):
        from phase2.contracts import check_reviewed_expectations
        case = {"calls": [{"arguments": [arg(0, "object_ref", "s")]}],
                "expected": [{"step": 0, "kind": "return", "target": "return",
                              "value": {"kind": "text_list", "value": [""]}}]}
        fixtures = {"s": {"kind": "text", "value": "/"}}
        with self.assertRaisesRegex(ContractError, "contradicts"):
            check_reviewed_expectations(case, fixtures, byte_write=False, topic_split=True)
        case["expected"][0]["value"]["value"] = ["", ""]
        check_reviewed_expectations(case, fixtures, byte_write=False, topic_split=True)

    def test_reviewed_buffer_observation_checks_bit_order(self):
        from phase2.contracts import check_reviewed_expectations
        case = {"calls": [{"arguments": [arg(0, "object_ref", "b"), arg(1, "int", 0), arg(2, "int", 128)]}],
                "expected": [{"step": 0, "kind": "out_parameter", "target": "param:0",
                              "value": {"kind": "bytes", "value": [1] + [0] * 7}}]}
        fixtures = {"b": {"kind": "bytes", "value": [0] * 8}}
        with self.assertRaisesRegex(ContractError, "contradicts"):
            check_reviewed_expectations(case, fixtures, byte_write=True, topic_split=False)
        case["expected"][0]["value"]["value"] = [0] * 7 + [1]
        check_reviewed_expectations(case, fixtures, byte_write=True, topic_split=False)
