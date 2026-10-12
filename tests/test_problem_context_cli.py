import io
import json
import tempfile
import unittest
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path

from tools.problem_context import main, read_bounded
from test_problem_context import pin, rows, wire
from problem_context import SOURCED, SOURCED_REVISION, WICKED


class ContextCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        raw = wire(rows())
        (self.root / "crosswalk.jsonl").write_bytes(raw)
        (self.root / "pin.json").write_text(json.dumps(pin(raw)), encoding="utf-8")
        self.args = ["--crosswalk", str(self.root / "crosswalk.jsonl"),
                     "--pin", str(self.root / "pin.json"), "--millennium-id", "M1",
                     "--millennium-namespace", SOURCED,
                     "--millennium-revision", SOURCED_REVISION, "--wicked-id", "P1",
                     "--wicked-namespace", WICKED, "--wicked-revision", SOURCED_REVISION]

    def call(self, extra=()):
        output = io.StringIO()
        with redirect_stdout(output):
            status = main(self.args + list(extra))
        return status, json.loads(output.getvalue())

    def test_cli_outputs_context_without_prose(self):
        status, result = self.call()
        self.assertEqual(status, 0)
        self.assertEqual(result["relationship"], "shared_mathematics")
        self.assertNotIn("private-sentinel", json.dumps(result))

    def test_cli_rejects_unsupported_dependency(self):
        status, result = self.call(["--claim", "dependency"])
        self.assertEqual(status, 2)
        self.assertEqual(result["error"], "invalid_or_unavailable_input")

    def test_cli_missing_file_error_is_redacted(self):
        status, result = self.call(["--crosswalk", str(self.root / "private-sentinel")])
        self.assertEqual(status, 2)
        self.assertNotIn("private-sentinel", json.dumps(result))

    def test_cli_pin_duplicate_key_rejected(self):
        (self.root / "pin.json").write_text('{"a":1,"a":2}', encoding="utf-8")
        self.assertEqual(self.call()[0], 2)

    def test_cli_missing_or_partial_event_args_rejected(self):
        self.assertEqual(self.call(["--event-line", "1"])[0], 2)

    def test_cli_event_reference_and_read_limit(self):
        raw = wire([{"source": "private-sentinel", "line": 1, "timestamp": None}])
        (self.root / "events.jsonl").write_bytes(raw)
        (self.root / "event-pin.json").write_text(json.dumps(pin(raw, "fixture:events")), encoding="utf-8")
        status, result = self.call(["--events", str(self.root / "events.jsonl"),
            "--event-pin", str(self.root / "event-pin.json"), "--event-line", "1"])
        self.assertEqual(status, 0)
        self.assertEqual(result["event"]["association"], "caller_selected_not_verified")
        with self.assertRaises(ValueError):
            read_bounded(str(self.root / "events.jsonl"), 10)

    def test_script_runs_outside_repository(self):
        script = Path(__file__).resolve().parents[1] / "tools" / "problem_context.py"
        completed = subprocess.run([sys.executable, "-I", "-B", str(script), *self.args],
            cwd=self.root, capture_output=True, timeout=60)
        self.assertEqual(completed.returncode, 0, completed.stderr.decode())
        self.assertEqual(json.loads(completed.stdout)["relationship"], "shared_mathematics")


if __name__ == "__main__":
    unittest.main()
