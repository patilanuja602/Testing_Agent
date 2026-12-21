import unittest

from phase2.common import ContractError
from phase2.sequence_contract import check_case, targets


def example(outcomes, result, ticked, reset, *, error=False):
    return {
        "setup": [
            {"target": "sequence:mode", "value": {"kind": "symbol", "value": "fresh_sync"}},
            {"target": "sequence:children", "value": {"kind": "text_list", "value": outcomes}},
        ],
        "calls": [{"arguments": []}], "target_ids": [],
        "expected": [
            {"kind": "error" if error else "return",
             "target": "exception" if error else "return", "value": {"kind": "symbol", "value": result}},
            {"kind": "dependency_call", "target": "sequence:ticked_children",
             "value": {"kind": "bytes", "value": ticked}},
            {"kind": "state", "target": "sequence:reset_children",
             "value": {"kind": "bool", "value": reset}},
        ],
    }


class SequenceContractTests(unittest.TestCase):
    def test_six_distinct_scenarios(self):
        examples = [
            (["RUNNING", "SUCCESS"], "RUNNING", [0], False),
            (["FAILURE", "SUCCESS"], "FAILURE", [0], True),
            (["SUCCESS", "SUCCESS"], "SUCCESS", [0, 1], True),
            ([], "SKIPPED", [], True),
            (["SKIPPED", "SKIPPED"], "SKIPPED", [0, 1], True),
            (["IDLE", "SUCCESS"], "BT::LogicError", [0], False),
        ]
        for i, (target, inputs) in enumerate(zip(targets(), examples)):
            with self.subTest(target=target["id"]):
                case = example(*inputs, error=i == 5)
                case["target_ids"] = [target["id"]]
                check_case(case, [target])

    def test_right_status_wrong_child_calls(self):
        case = example(["RUNNING", "SUCCESS"], "RUNNING", [0, 1], False)
        with self.assertRaisesRegex(ContractError, "ticked_children"):
            check_case(case, [])

    def test_return_only_is_incomplete(self):
        case = example(["SUCCESS"], "SUCCESS", [0], True)
        case["expected"] = case["expected"][:1]
        with self.assertRaisesRegex(ContractError, "reset assertions"):
            check_case(case, [])

    def test_no_receiver_setup_is_incomplete(self):
        case = example([], "SKIPPED", [], True)
        case["setup"] = []
        with self.assertRaisesRegex(ContractError, "synchronous receiver"):
            check_case(case, [])

    def test_exception_alias_preserves_original(self):
        case = example(["IDLE", "SUCCESS"], "LogicError", [0], False, error=True)
        check_case(case, [])
        self.assertEqual(case["expected"][0]["value"]["value"], "LogicError")
        case["expected"][0]["value"]["value"] = "Other::LogicError"
        with self.assertRaisesRegex(ContractError, "throws LogicError"):
            check_case(case, [])

    def test_retry_feedback_explains_reset_operation(self):
        case = example(["SUCCESS"], "SUCCESS", [0], False)
        with self.assertRaisesRegex(ContractError, r"resetChildren\(\) was invoked"):
            check_case(case, [])

    def test_qualified_return_does_not_hide_wrong_status(self):
        check_case(example([], "BT::NodeStatus::SKIPPED", [], True), [])
        with self.assertRaisesRegex(ContractError, "final return"):
            check_case(example([], "BT::NodeStatus::RUNNING", [], True), [])
