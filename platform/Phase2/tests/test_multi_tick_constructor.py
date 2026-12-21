"""Unit tests for the optional data-driven multi-tick setup constructor."""
import json
import tempfile
import unittest
from pathlib import Path

from phase2.multi_tick_constructor import construct_setup, run_multi_tick_if_supported


class MultiTickConstructorTests(unittest.TestCase):
    def test_construct_setup_validates_order_and_statuses(self):
        scenario = {
            "setup_id": "SYSTEM_CONSTRUCTED",
            "children": ["cond", "worker"],
            "ticks": [
                {"tick": 1, "outcomes": {"cond": "SUCCESS", "worker": "RUNNING"}},
                {"tick": 2, "outcomes": {"cond": "FAILURE", "worker": "RUNNING"}},
            ],
        }
        setup = construct_setup(scenario)
        self.assertEqual(setup["origin"], "SYSTEM_CONSTRUCTED")
        self.assertEqual(setup["ticks"], [["SUCCESS", "RUNNING"], ["FAILURE", "RUNNING"]])

    def test_rejects_idle_and_out_of_order_ticks(self):
        bad_idle = {
            "setup_id": "SYSTEM_CONSTRUCTED",
            "children": ["a", "b"],
            "ticks": [{"tick": 1, "outcomes": {"a": "IDLE", "b": "SUCCESS"}}],
        }
        with self.assertRaises(ValueError):
            construct_setup(bad_idle)

        bad_order = {
            "setup_id": "SYSTEM_CONSTRUCTED",
            "children": ["a", "b"],
            "ticks": [{"tick": 2, "outcomes": {"a": "SUCCESS", "b": "SUCCESS"}}],
        }
        with self.assertRaises(ValueError):
            construct_setup(bad_order)

    def test_unsupported_function_reports_no_compatible_adapter(self):
        with tempfile.TemporaryDirectory() as td:
            m = Path(td) / "manifest.json"
            m.write_text(json.dumps({"functions": {}}), encoding="utf-8")
            supported, res = run_multi_tick_if_supported("foo.cpp|C++|bar()", m)
            self.assertFalse(supported)
            self.assertEqual(res["multi_tick_status"], "UNSUPPORTED_NO_COMPATIBLE_ADAPTER")


if __name__ == "__main__":
    unittest.main()
