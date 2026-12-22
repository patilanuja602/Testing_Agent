import copy
import hashlib
import json
import unittest

from phase2.phase1_ingestion import InputError, build_selection


def function(n, ccn):
    f = {"function_id": f"src/a.c|C|f{n}(int)", "function": f"f{n}", "file": "src/a.c",
         "signature": f"f{n}(int)", "ccn": ccn, "language": "C", "origin": "source",
         "configuration": "Debug", "configuration_metadata": {}, "analysis_status": "Successful", "warnings": [],
         "source_metadata": {"has_body": True, "source_body": "{ return x; } // α", "body_availability": "available",
                             "file_sha256": "a" * 64, "sha256_availability": "available"},
         "return_type_info": {"availability": "available", "type_spelling": "int"}}
    for k in ("parameters_info", "branch_facts", "call_dependencies", "variable_dependencies", "type_dependencies"):
        f[k] = []
        f["parameters_availability" if k == "parameters_info" else k + "_availability"] = "available"
    return f


def report(*functions):
    return {"schema_version": "1.0.0", "origin": "source", "project_name": "synthetic",
            "summary": {"functions_total": len(functions)}, "functions": list(functions)}


def run(r, mode="all", threshold=None):
    return build_selection(json.dumps(r).encode(), mode=mode, threshold=threshold)


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.report = report(*(function(i, c) for i, c in enumerate([1, 3, 4, 10, 11, None])))

    def test_strict_gt(self):
        x = run(self.report, "gt", 3)
        self.assertEqual([r["ccn"] for r in x["rows"] if r["selection"] == "selected"], [4, 10, 11])

    def test_ge(self):
        x = run(self.report, "ge", 3)
        self.assertEqual(x["counts"]["selected"], 4)

    def test_gt_ten(self):
        self.assertEqual(run(self.report, "gt", 10)["counts"]["selected"], 1)

    def test_unknown_not_lost(self):
        self.assertEqual(run(self.report, "gt", 3)["counts"]["unclassified"], 1)
        self.assertEqual(run(self.report)["rows"][-1]["readiness"], "needs_review")

    def test_all(self):
        self.assertEqual(run(self.report)["counts"]["selected"], 6)

    def test_reconciled(self):
        c = run(self.report)["counts"]
        self.assertEqual(c["selected"] + c["excluded"] + c["unclassified"], 6)
        self.assertEqual(c["ready_for_context"] + c["needs_review"], c["selected"])

    def test_full_preservation(self):
        self.report["functions"][0]["future_field"] = {"nested": [1, 2]}
        raw = json.dumps(self.report, ensure_ascii=False).encode()
        x = build_selection(raw, mode="all")
        self.assertEqual(x["phase1_export_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual([r["phase1_function"] for r in x["rows"]], self.report["functions"])

    def test_warning_review(self):
        f = function(0, 1); f["warnings"] = ["uncertain"]
        self.assertEqual(run(report(f))["rows"][0]["readiness"], "needs_review")

    def test_variant_review(self):
        f = function(0, 1); f["configuration_metadata"] = {"Debug": {}, "Release": {}}
        row = run(report(f))["rows"][0]
        self.assertEqual(row["readiness"], "needs_review")
        self.assertEqual(row["phase1_function"], f)

    def test_source_missing(self):
        f = function(0, 1); f["source_metadata"] = None
        self.assertIn("SOURCE_BODY_UNAVAILABLE", run(report(f))["rows"][0]["reasons"])

    def test_excel_rejected(self):
        self.report["origin"] = "excel"
        with self.assertRaises(InputError): run(self.report)

    def test_version_rejected(self):
        self.report["schema_version"] = "2.0.0"
        with self.assertRaises(InputError): run(self.report)

    def test_duplicate_id(self):
        f = function(1, 2)
        with self.assertRaises(InputError): run(report(f, copy.deepcopy(f)))

    def test_duplicate_json_key(self):
        with self.assertRaises(InputError): build_selection(b'{"functions":[],"functions":[]}', mode="all")

    def test_invalid_ccn(self):
        for c in [True, 0, -1, 1.5, "3"]:
            with self.subTest(c=c), self.assertRaises(InputError): run(report(function(1, c)))

    def test_invalid_selection(self):
        for mode, val in [("all", 3), ("gt", None), ("ge", True), ("gt", 0)]:
            with self.subTest(mode=mode, val=val), self.assertRaises(InputError): run(self.report, mode, val)

    def test_count_mismatch(self):
        self.report["summary"]["functions_total"] = 0
        with self.assertRaises(InputError): run(self.report)

    def test_empty(self):
        self.assertEqual(run(report())["counts"]["selected"], 0)

    def test_partial_metadata(self):
        f = function(0, 1); f["branch_facts_availability"] = "partial"
        self.assertIn("REVIEW_BRANCH_FACTS", run(report(f))["rows"][0]["reasons"])

    def test_invalid_hash(self):
        f = function(0, 1); f["source_metadata"]["file_sha256"] = "bad"
        self.assertIn("SOURCE_HASH_UNAVAILABLE_OR_INVALID", run(report(f))["rows"][0]["reasons"])

    def test_cpp_constructor_not_applicable_return_type_accepted(self):
        f = function(0, 2)
        f["language"] = "C++"
        f["kind"] = "constructor"
        f["return_type_info"] = {"availability": "not_applicable", "type_category": "not_applicable"}
        row = run(report(f))["rows"][0]
        self.assertEqual(row["readiness"], "ready_for_context")
        self.assertNotIn("REVIEW_RETURN_TYPE", row["reasons"])

    def test_ordinary_function_missing_return_type_blocked(self):
        for avail in ("not_applicable", "unavailable", "partial"):
            with self.subTest(avail=avail):
                f = function(0, 2)
                f["language"] = "C++"
                f["kind"] = "function"
                f["return_type_info"] = {"availability": avail}
                row = run(report(f))["rows"][0]
                self.assertEqual(row["readiness"], "needs_review")
                self.assertIn("REVIEW_RETURN_TYPE", row["reasons"])

if __name__ == "__main__": unittest.main()
