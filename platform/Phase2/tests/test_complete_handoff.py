"""Strict design handoff with genuine hash-linked exports."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from phase2.common import ContractError, identity
from phase2.review import review_package
from phase2.store import Store


def candidate(cid, value=1, status="EXPECTATION_VERIFIED"):
    return {"case_id": cid, "expectation_check": {"status": status},
            "case": {"target_ids": ["behavior"], "questions": [], "setup": [],
                     "calls": [{"arguments": [{"index": 0, "value": {"kind": "int", "value": value}}]}],
                     "expected": [{"value": {"kind": "int", "value": value}}]}}


def decision(case, action="APPROVE"):
    return {"case_id": case["case_id"], "candidate_sha256": identity(case),
            "decision": action, "reason": "Test review",
            "verified_target_ids": ["behavior"] if action == "APPROVE" else []}


class CompleteHandoffTests(unittest.TestCase):
    def review(self, cases, decisions, *, pair=False, missing=False):
        targets = [{"id": "behavior", "requires_pair": pair}]
        if missing:
            targets.append({"id": "missing"})
        row = {"row_index": 0, "selection": "selected", "function_id": "function",
               "status": "DONE", "source_snapshot": {}, "cases": cases, "intent_targets": targets,
               "source_verification": {"status": "FILE_AND_BODY_BYTES_VERIFIED"}}
        snapshot = {"model": {"backend": "llama.cpp-loopback"},
                    "selection_counts": {"selected": 1, "excluded": 0, "unclassified": 0}}
        with TemporaryDirectory() as directory:
            with Store(Path(directory) / "run.db", snapshot) as store:
                store.save(0, row)
                run = store.export()
        return review_package(run, {"version": "1.0", "run_sha256": identity(run),
                                    "reviewer": "Reviewer", "approval_id": "test-1",
                                    "decisions": decisions})

    def test_missing_behavior_blocks_entire_export(self):
        case = candidate("a")
        report = self.review([case], [decision(case)], missing=True)
        self.assertEqual(report["status"], "BLOCKED_INCOMPLETE_HANDOFF")
        self.assertEqual(report["approved_cases"], [])
        self.assertEqual(report["withheld_approved_case_ids"], ["a"])
        self.assertEqual(report["function_gaps"][0]["unreviewed_targets"], ["missing"])

    def test_zero_or_unreviewed_cases_block_handoff(self):
        for cases in ([], [candidate("a")]):
            with self.subTest(cases=len(cases)):
                self.assertEqual(self.review(cases, [])["status"], "BLOCKED_INCOMPLETE_HANDOFF")

    def test_wrong_candidate_is_never_approved(self):
        bad = candidate("bad", status="EXPECTATION_MISMATCH")
        with self.assertRaisesRegex(ContractError, "unverified expectation"):
            self.review([bad], [decision(bad)])

    def test_rejected_case_stays_in_audit(self):
        good = candidate("good")
        bad = candidate("bad", status="EXPECTATION_MISMATCH")
        r = self.review([good, bad], [decision(good), decision(bad, "REJECT")])
        self.assertEqual(r["status"], "REVIEWED_HANDOFF")
        self.assertEqual([a["candidate"]["case_id"] for a in r["approved_cases"]], ["good"])
        self.assertEqual(r["rejected_or_deferred"][0]["case_id"], "bad")
        self.assertEqual(r["execution_coverage"], "NOT_MEASURED_PHASE3")

    def test_pair_requires_distinct_stimuli(self):
        a, b, c = candidate("a"), candidate("b"), candidate("c", 2)
        self.assertEqual(self.review([a, b], [decision(a), decision(b)], pair=True)["approved_cases"], [])
        self.assertEqual(self.review([a, c], [decision(a), decision(c)], pair=True)["status"], "REVIEWED_HANDOFF")
