import unittest

from phase2.common import ContractError
from phase2.sequence_contract import targets
from phase2.sequence_setup_trial import assess, messages_for


class SetupTrialTests(unittest.TestCase):
    def setUp(self):
        self.target = targets()[0]
        self.plan = {"mode": "fresh_sync", "children": ["RUNNING", "SUCCESS"],
                     "observe": ["return_or_exception", "ticked_children", "child_statuses_after"]}
        self.reference = {"label": "RAW[0]", "return_or_exception": "REFERENCE_SENTINEL",
                          "ticked_children": [0], "child_statuses_after": ["RUNNING", "IDLE"]}

    def test_reference_values_never_enter_prompt(self):
        prompt = messages_for("{ body; }", self.target)
        self.assertNotIn("REFERENCE_SENTINEL", str(prompt))
        outcome = assess(self.plan, self.target, self.reference)
        self.assertEqual(outcome["attached_observations"]["return_or_exception"], "REFERENCE_SENTINEL")
        self.assertEqual(outcome["reset_invocation"], "NOT_DIRECTLY_OBSERVED")

    def test_changed_stimulus_is_rejected(self):
        with self.assertRaisesRegex(ContractError, "recorded stimulus"):
            assess(dict(self.plan, children=["SUCCESS"]), self.target, self.reference)

    def test_model_cannot_supply_expectations_or_repeat_observations(self):
        with self.assertRaises(ContractError):
            assess(dict(self.plan, expected="SUCCESS"), self.target, self.reference)
        with self.assertRaisesRegex(ContractError, "distinct observable"):
            assess(dict(self.plan, observe=["return_or_exception"] * 3), self.target, self.reference)
