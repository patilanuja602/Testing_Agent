import unittest
from phase2.sequence_discovery import assess, discovery_messages


class DiscoveryTests(unittest.TestCase):
    def test_held_out_lists_are_absent_from_prompt(self):
        messages = discovery_messages("PINNED SOURCE")
        self.assertEqual(messages[1]["content"], "PINNED SOURCE")
        self.assertNotIn("all_skipped", str(messages))

    def test_duplicate_invalid_and_novel_outcomes_do_not_count_as_covered(self):
        fields = ["return_or_exception", "ticked_children", "child_statuses_after"]
        empty = {"mode": "fresh_sync", "children": [], "observe": fields}
        saved = {(): {"return_or_exception": "SKIPPED", "ticked_children": [], "child_statuses_after": []}}
        records, covered = assess([empty, empty, dict(empty, children=["SUCCESS"]),
                                   dict(empty, children=["bad"])], saved)
        self.assertEqual(covered, ["empty"])
        self.assertEqual([r["status"] for r in records],
                         ["OBSERVED", "DUPLICATE_SETUP", "PENDING_NEW_CPP_EXECUTION", "INVALID_SETUP"])

    def test_boundary_completion_keeps_system_cases_separate(self):
        from phase2.sequence_discovery import add_missing_collection_sizes
        fields = ["return_or_exception", "ticked_children", "child_statuses_after"]
        model = [{"status": "OBSERVED", "original_plan": {
            "mode": "fresh_sync", "children": ["RUNNING", "SUCCESS"], "observe": fields}}]
        saved = {(): {"return_or_exception": "SKIPPED", "ticked_children": [], "child_statuses_after": []}}
        result = add_missing_collection_sizes(model, saved)
        self.assertEqual(len(model), 1)
        self.assertEqual(result["size_buckets_proposed_by_model"], ["many"])
        by_bucket = {r["size_bucket"]: r for r in result["system_added_records"]}
        self.assertEqual(by_bucket["zero"]["behavior"], "empty")
        self.assertEqual(by_bucket["one"]["status"], "PENDING_NEW_CPP_EXECUTION")
        self.assertEqual(result["system_observed_behaviors"], ["empty"])
