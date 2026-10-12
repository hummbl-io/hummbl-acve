"""Alignment must bind shared bytes and compare each consumer to its oracle."""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("alignment_tool", ROOT / "tools/check_alignment.py")
alignment = importlib.util.module_from_spec(spec)
spec.loader.exec_module(alignment)


class AlignmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.personal, self.enterprise = root / "personal", root / "enterprise"
        for checkout, schema in ((self.personal, "schemas"), (self.enterprise, "contracts")):
            (checkout / schema).mkdir(parents=True)
            (checkout / schema / "observation.schema.json").write_text("{}", encoding="utf-8")
            (checkout / "conformance").mkdir()
            (checkout / alignment.CORPUS).write_text("{}", encoding="utf-8")
        self.report = {"format": "acve-consumer-conformance/0.1.0", "implementation": "test",
                       "passed": True, "cases": [{"id": "case-one", "accepted": True,
                       "passed": True, "outcome": {"result": "true"}}]}

    def test_equal_contracts_and_results(self):
        with patch.object(alignment, "consumer", return_value=self.report):
            result = alignment.check(self.personal, self.enterprise)
        self.assertTrue(result["passed"])
        self.assertEqual([], result["differences"])

    def test_shared_contract_drift_stops_before_execution(self):
        (self.enterprise / "contracts/observation.schema.json").write_text('{"changed":true}', encoding="utf-8")
        with patch.object(alignment, "consumer") as execute:
            result = alignment.check(self.personal, self.enterprise)
        execute.assert_not_called()
        self.assertFalse(result["passed"])
        self.assertEqual(["shared_contract_drift"], result["differences"])

    def test_corpus_drift_is_also_contract_drift(self):
        (self.enterprise / alignment.CORPUS).write_text('{"changed":true}', encoding="utf-8")
        with patch.object(alignment, "consumer") as execute:
            result = alignment.check(self.personal, self.enterprise)
        execute.assert_not_called()
        self.assertFalse(result["passed"])

    def test_equal_but_wrong_results_do_not_pass(self):
        wrong = copy.deepcopy(self.report)
        wrong["passed"] = wrong["cases"][0]["passed"] = False
        with patch.object(alignment, "consumer", return_value=wrong):
            result = alignment.check(self.personal, self.enterprise)
        self.assertFalse(result["passed"])
        self.assertEqual([], result["differences"])

    def test_different_outcomes_fail(self):
        changed = copy.deepcopy(self.report)
        changed["cases"][0]["outcome"]["result"] = "unknown"
        with patch.object(alignment, "consumer", side_effect=[self.report, changed]):
            result = alignment.check(self.personal, self.enterprise)
        self.assertFalse(result["passed"])
        self.assertEqual(["case-one"], result["differences"])

    def test_missing_case_cannot_be_ignored(self):
        changed = copy.deepcopy(self.report)
        changed["cases"] = []
        with patch.object(alignment, "consumer", side_effect=[self.report, changed]):
            result = alignment.check(self.personal, self.enterprise)
        self.assertFalse(result["passed"])
        self.assertEqual(["case-one"], result["differences"])

    def test_failed_consumer_cannot_be_compatibility(self):
        with patch.object(alignment.subprocess, "run") as run:
            run.return_value.returncode = 2
            with self.assertRaises(ValueError):
                alignment.consumer(self.personal, "personal")

    def test_isolated_python_uses_selected_root(self):
        # This test isolates invocation wiring; report verification is exercised
        # with real corpus evidence in test_replay_adversarial.py.
        with patch.object(alignment.subprocess, "run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = json.dumps(self.report)
            with patch.object(alignment, 'verify_report') as verify:
                alignment.consumer(self.personal, "personal")
            verify.assert_called_once()
        args = run.call_args.args[0]
        self.assertIn("-I", args)
        self.assertIn("-B", args)
        self.assertEqual(str(self.personal), args[args.index("--root") + 1])
        self.assertEqual(60, run.call_args.kwargs["timeout"])


if __name__ == "__main__":
    unittest.main()
