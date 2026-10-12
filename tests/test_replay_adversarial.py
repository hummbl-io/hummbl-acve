"""Advisory adversarial regressions; failures are fix requests, not waived tests.

Synthetic inputs only. Child-process reports are injected at the subprocess
boundary; the baseline report is produced by the real local consumer. No remote
checkout, network, implementation changes, or corpus changes are needed.
"""
from __future__ import annotations

import copy
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from observation import seal_observation
from observation_replay import ReplayError, replay


ROOT = Path(__file__).resolve().parents[1]
CORPUS = json.loads((ROOT / "conformance/observation-v0.1.0.json").read_bytes())
AT = "2026-01-01T12:30:00Z"
QUERY = {"eq": {"path": "/model/name", "value": "model-a"}}


def tool(name):
    spec = importlib.util.spec_from_file_location(
        "adversarial_" + name, ROOT / "tools" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


alignment = tool("check_alignment")
consumer_tool = tool("observation_consumer")


def event(identity="obs-a", epoch=0, **subject):
    document = copy.deepcopy(CORPUS["base"])
    document["observation_id"] = identity
    document["subject"].update(configuration_epoch=epoch, **subject)
    return seal_observation(document)


class ReplayAdversarialTests(unittest.TestCase):
    def test_exact_batch_limit_all_unique(self):
        documents = [event(str(index), epoch=index) for index in range(1024)]
        result = replay(documents, QUERY, at=AT)
        self.assertEqual(len(result["events"]), 1024)
        self.assertEqual(len(result["evaluations"]), 1024)
        self.assertEqual(result["sessions"][0]["configuration_epochs"], list(range(1024)))

    def test_duplicate_deliveries_count_toward_batch_limit_before_validation(self):
        document = event()
        result = replay([document] * 1024, QUERY, at=AT)
        self.assertEqual(result["duplicate_count"], 1023)
        self.assertEqual(len(result["evaluations"]), 1)
        with patch("observation_replay.validate_observation") as validate:
            with self.assertRaisesRegex(ReplayError, "invalid_batch_size_or_type"):
                replay([document] * 1025, QUERY, at=AT)
            validate.assert_not_called()

    def test_late_invalid_document_prevents_any_evaluation(self):
        bad = event("bad")
        bad["assertions"][0]["value"] = "PRIVATE-SENTINEL"
        with patch("observation_replay.evaluate_observation") as evaluate:
            with self.assertRaisesRegex(ReplayError, "^invalid_observation$"):
                replay([event(str(i)) for i in range(20)] + [bad], QUERY, at=AT)
            evaluate.assert_not_called()

    def test_observation_id_cannot_be_reused_across_identity_dimensions(self):
        for field in ("agent", "host", "surface", "session_id", "execution_id"):
            with self.subTest(field=field):
                with self.assertRaisesRegex(ReplayError, "observation_id_collision"):
                    replay([event(), event(**{field: "other"})], QUERY, at=AT)

    def test_each_session_key_dimension_isolates_epoch_history(self):
        for field in ("agent", "host", "surface", "session_id"):
            with self.subTest(field=field):
                result = replay([event("a", 9), event("b", 0, **{field: "other"}),
                                 event("c", 10)], QUERY, at=AT)
                self.assertEqual([s["configuration_epochs"] for s in result["sessions"]],
                                 [[9, 10], [0]])

    def test_new_execution_does_not_reset_same_session_epoch(self):
        with self.assertRaisesRegex(ReplayError, "configuration_epoch_regression"):
            replay([event("a", 9, execution_id="exec-a"),
                    event("b", 0, execution_id="exec-b")], QUERY, at=AT)

    def test_old_duplicate_is_idempotent_after_epoch_advance(self):
        first = event("a", 2)
        result = replay([first, event("b", 3), copy.deepcopy(first)], QUERY, at=AT)
        self.assertEqual(result["duplicate_count"], 1)
        self.assertEqual(result["sessions"][0]["configuration_epochs"], [2, 3])

    def test_changed_timestamp_is_id_collision_even_when_result_agrees(self):
        changed = event()
        changed["observed_at"] = "2026-01-01T12:01:00Z"
        with self.assertRaisesRegex(ReplayError, "observation_id_collision"):
            replay([event(), seal_observation(changed)], QUERY, at=AT)

    def test_malformed_objects_and_cycles_have_value_free_replay_errors(self):
        cyclic = event()
        cyclic["assertions"][0]["value"] = cyclic
        for invalid in (None, [], "PRIVATE-SENTINEL", {"PRIVATE-SENTINEL": 1}, cyclic):
            with self.subTest(kind=type(invalid).__name__):
                with self.assertRaisesRegex(ReplayError, "^invalid_observation$"):
                    replay([invalid], QUERY, at=AT)

    def test_receipts_cannot_upgrade_configured_or_expired_evidence(self):
        document = event()
        document["receipts"] = dict.fromkeys(document["receipts"], "succeeded")
        document["assertions"][0]["basis"] = "configured"
        result = replay([seal_observation(document)], QUERY, at="2026-01-01T13:00:00Z")
        self.assertEqual(result["evaluations"][0]["result"], "unknown")
        self.assertEqual(result["evaluations"][0]["reasons"],
                         ["expired", "non_observed_evidence"])


class AlignmentAdversarialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = consumer_tool.run(ROOT, "enterprise", ROOT / alignment.CORPUS)
        if cls.baseline["passed"] is not True:
            raise AssertionError("Real local consumer baseline failed")

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.personal = Path(temporary.name) / "personal"
        self.enterprise = Path(temporary.name) / "enterprise"
        for root, schema_dir in ((self.personal, "schemas"), (self.enterprise, "contracts")):
            (root / schema_dir).mkdir(parents=True)
            (root / schema_dir / "observation.schema.json").write_bytes(
                (ROOT / "contracts/observation.schema.json").read_bytes())
            (root / "conformance").mkdir()
            (root / alignment.CORPUS).write_bytes((ROOT / alignment.CORPUS).read_bytes())
            implementation = root / ('acve/observation.py' if root == self.personal else 'observation.py')
            implementation.parent.mkdir(exist_ok=True)
            implementation.write_bytes((ROOT / 'observation.py').read_bytes())
        self.report = copy.deepcopy(self.baseline)

    def invoke(self, stdout=None, returncode=0, summary=False):
        output = io.StringIO()
        response = subprocess.CompletedProcess(
            args=[], returncode=returncode,
            stdout=json.dumps(self.report) if stdout is None else stdout, stderr="")
        argv = ["--personal-root", str(self.personal), "--enterprise-root", str(self.enterprise)]
        if summary:
            argv.append("--summary")
        # Give each baseline response the appropriate implementation label.
        def child(args, **kwargs):
            result = copy.copy(response)
            if stdout is None:
                report = copy.deepcopy(self.report)
                report["implementation"] = args[args.index("--kind") + 1]
                result.stdout = json.dumps(report)
            return result
        with patch.object(alignment.subprocess, "run", side_effect=child), redirect_stdout(output):
            code = alignment.main(argv)
        return code, json.loads(output.getvalue())

    def assert_rejected(self, **kwargs):
        code, result = self.invoke(**kwargs)
        self.assertIn(code, (1, 2), "invalid consumer evidence produced exit 0")
        self.assertIs(result["passed"], False)

    def test_real_report_positive_control(self):
        code, result = self.invoke()
        self.assertEqual(code, 0)
        self.assertIs(result["passed"], True)

    def test_both_consumers_omitting_all_cases_cannot_pass(self):
        self.report["cases"] = []
        self.assert_rejected()

    def test_both_consumers_omitting_same_one_case_cannot_pass(self):
        self.report["cases"].pop()
        self.assert_rejected()

    def test_failed_row_cannot_be_overridden_by_top_level_pass(self):
        self.report["cases"][0]["passed"] = False
        self.assert_rejected()

    def test_duplicate_case_id_cannot_hide_failed_delivery(self):
        failed = copy.deepcopy(self.report["cases"][0])
        failed["passed"] = False
        self.report["cases"].insert(0, failed)
        self.assert_rejected()

    def test_equal_wrong_outcome_cannot_override_explicit_corpus_oracle(self):
        row = next(row for row in self.report["cases"] if row["id"] == "known-match")
        row["outcome"]["result"] = "false"
        self.assert_rejected()

    def test_report_must_bind_the_corpus_actually_hashed(self):
        self.report["corpus_sha256"] = "0" * 64
        self.assert_rejected()

    def test_nonzero_child_exit_cannot_be_overridden_by_pass_claim(self):
        self.assert_rejected(returncode=1)

    def test_pass_flag_requires_boolean_not_truthy_json(self):
        for value in ("false", 1, [False], {"false": True}):
            with self.subTest(value=value):
                self.report["passed"] = value
                self.assert_rejected()

    def test_malformed_json_reports_return_structured_error(self):
        for raw in ("{", "{}{}", "PRIVATE-SENTINEL", ""):
            with self.subTest(raw=raw):
                code, result = self.invoke(stdout=raw)
                self.assertEqual(code, 2)
                self.assertEqual(result["error"], "input_or_consumer_error")
                self.assertNotIn("PRIVATE-SENTINEL", json.dumps(result))

    def test_json_scalar_or_array_reports_return_structured_error(self):
        for raw in ("null", "[]", "true", "42", '"PRIVATE-SENTINEL"'):
            with self.subTest(raw=raw):
                code, result = self.invoke(stdout=raw)
                self.assertEqual(code, 2)
                self.assertEqual(result["error"], "input_or_consumer_error")

    def test_wrong_case_shapes_return_structured_error(self):
        for cases in (None, {}, [None], [{}], [{"id": []}]):
            with self.subTest(cases=cases):
                self.report["cases"] = cases
                code, result = self.invoke()
                self.assertEqual(code, 2)
                self.assertEqual(result["error"], "input_or_consumer_error")

    def test_duplicate_json_report_keys_are_rejected(self):
        raw = json.dumps(self.report)
        # Prepend a conflicting key; permissive json.loads keeps the last one.
        raw = '{"passed":false,' + raw[1:]
        self.assert_rejected(stdout=raw)

    def test_deep_report_json_returns_structured_error(self):
        code, result = self.invoke(stdout="[" * 2000 + "]" * 2000)
        self.assertEqual(code, 2)
        self.assertEqual(result["error"], "input_or_consumer_error")

    def test_summary_missing_metadata_returns_structured_error(self):
        del self.report["implementation_sha256"]
        code, result = self.invoke(summary=True)
        self.assertEqual(code, 2)
        self.assertEqual(result["error"], "input_or_consumer_error")

    def test_timeout_returns_structured_error_without_stderr(self):
        output = io.StringIO()
        error = subprocess.TimeoutExpired("consumer", 60, stderr="PRIVATE-SENTINEL")
        with patch.object(alignment.subprocess, "run", side_effect=error), redirect_stdout(output):
            code = alignment.main(["--personal-root", str(self.personal),
                                   "--enterprise-root", str(self.enterprise)])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(output.getvalue())["error"], "input_or_consumer_error")
        self.assertNotIn("PRIVATE-SENTINEL", output.getvalue())


if __name__ == "__main__":
    unittest.main()
