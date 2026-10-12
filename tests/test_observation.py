"""Synthetic offline observations, independent of the personal implementation."""

import copy
import hashlib
import itertools
import json
import unittest
from unittest.mock import patch

from observation import (
    ObservationError, evaluate_observation, load_observation,
    seal_observation, validate_observation,
)


AT = "2026-01-01T12:30:00Z"


def document(value=None):
    return {
        "format": "acve-observation/0.1.0", "observation_id": "synthetic-1",
        "observed_at": "2026-01-01T12:00:00Z", "valid_until": "2026-01-01T13:00:00Z",
        "subject": {"agent": "example", "host": "example", "surface": "example",
                    "session_id": "session-1", "execution_id": "execution-1", "configuration_epoch": 0},
        "source": {"repository": "example/repository", "revision": "a" * 40, "path": "data/example.json"},
        "assertions": [{"path": "/a", "status": "known", "basis": "observed",
                        "evidence_ref": "synthetic:receipt", "value": value}],
        "links": [{"rel": "objective", "namespace": "example/objective", "id": "1", "revision": "1"}],
        "receipts": {"invocation": "succeeded", "transport": "failed",
                     "durability": "unknown", "evaluation": "not_attempted"},
    }


def eq(value=None, path="/a"):
    return {"eq": {"path": path, "value": value}}


class ObservationTests(unittest.TestCase):
    def evaluate(self, doc, expression, at=AT):
        return evaluate_observation(seal_observation(doc), expression, at=at)

    def test_seal_roundtrip_digest_and_deep_copy(self):
        original = document({"\U00010000": [True, None], "\ue000": "caf\u00e9"})
        saved = copy.deepcopy(original)
        sealed = seal_observation(original)
        expected = hashlib.sha256(json.dumps(original, sort_keys=True, ensure_ascii=True,
                                            separators=(",", ":"), allow_nan=False).encode("ascii")).hexdigest()
        self.assertEqual(sealed["integrity"]["sha256"], expected)
        self.assertEqual(load_observation(json.dumps(sealed).encode()), sealed)
        self.assertEqual(validate_observation(sealed), [])
        self.assertEqual(original, saved)
        sealed["assertions"][0]["value"]["\U00010000"].append(3)
        self.assertEqual(original, saved)

    def test_exact_result_and_identity(self):
        sealed = seal_observation(document())
        self.assertEqual(evaluate_observation(sealed, eq(), at=AT), {
            "format": "acve-observation-result/0.1.0", "observation_id": "synthetic-1",
            "observation_sha256": sealed["integrity"]["sha256"], "execution_id": "execution-1",
            "session_id": "session-1", "configuration_epoch": 0, "result": "true", "reasons": []})

    def test_each_call_revalidates_mutable_input(self):
        sealed = seal_observation(document())
        sealed["observed_at"] = "2026-01-01T11:00:00Z"
        self.assertIn("digest_mismatch", validate_observation(sealed)[0])
        with self.assertRaises(ObservationError):
            evaluate_observation(sealed, eq(), at=AT)
        with self.assertRaises(ObservationError):
            load_observation(json.dumps(sealed).encode())
        self.assertNotEqual(sealed["integrity"], seal_observation(sealed)["integrity"])

    def test_all_status_basis_combinations(self):
        for status, basis in itertools.product(("known", "unknown", "invalid", "unavailable"),
                                               ("observed", "configured", "inferred")):
            with self.subTest(status=status, basis=basis):
                doc = document()
                entry = doc["assertions"][0]
                entry.update(status=status, basis=basis)
                if status != "known":
                    del entry["value"]
                expected = ([] if basis == "observed" else ["non_observed_evidence"])
                if status != "known":
                    expected.append(status + "_evidence")
                result = self.evaluate(doc, eq())
                self.assertEqual(result["reasons"], sorted(expected))
                self.assertEqual(result["result"], "unknown" if expected else "true")

    def test_kleene_truth_tables_and_retained_reasons(self):
        for op, a, b in itertools.product(("all", "any"), (True, False, None), (True, False, None)):
            leaves = [eq(None if value else 1, "/missing" if value is None else "/a") for value in (a, b)]
            dominant = False if op == "all" else True
            expected = dominant if dominant in (a, b) else None if None in (a, b) else not dominant
            result = self.evaluate(document(), {op: leaves})
            self.assertEqual(result["result"], "unknown" if expected is None else str(expected).lower())
            self.assertEqual(result["reasons"], ["missing_evidence"] if None in (a, b) else [])

    def test_exists_null_false_and_missing(self):
        for value in (None, False, 0, [], {}):
            for desired in (True, False):
                expression = {"exists": {"path": "/a", "value": desired}}
                self.assertEqual(self.evaluate(document(value), expression)["result"], str(desired).lower())
                expression["exists"]["path"] = "/absent"
                self.assertEqual(self.evaluate(document(value), expression)["result"], "unknown")

    def test_recursive_type_aware_equality(self):
        for left, right in ((True, 1), (False, 0), ([True], [1]), ({"x": False}, {"x": 0}), ([], {})):
            self.assertEqual(self.evaluate(document(left), eq(right))["result"], "false")
        self.assertEqual(self.evaluate(document({"b": 1, "a": 2}), eq({"a": 2, "b": 1}))["result"], "true")

    def test_time_boundaries_offsets_and_precision(self):
        for at, expected in (("2026-01-01T11:59:59Z", "not_yet_valid"),
                             ("2026-01-01T13:00:00Z", "expired"),
                             ("2026-01-01T07:00:00-05:00", None)):
            result = self.evaluate(document(), eq(), at)
            self.assertEqual(result["reasons"], [expected] if expected else [])
        doc = document()
        doc["observed_at"] = "2026-01-01T12:00:00.0000001Z"
        doc["valid_until"] = "2026-01-01T12:00:00.0000002Z"
        self.assertEqual(self.evaluate(doc, eq(), doc["observed_at"])["result"], "true")
        self.assertEqual(self.evaluate(doc, eq(), doc["valid_until"])["reasons"], ["expired"])
        self.assertEqual(self.evaluate(document(), eq(path="/missing"), "2027-01-01T00:00:00Z")["reasons"],
                         ["expired", "missing_evidence"])

    def test_invalid_timestamps_and_intervals(self):
        for stamp in ("2026-01-01", "2026-01-01T12:00:00", "2026-02-30T12:00:00Z",
                      "2026-01-01 12:00:00Z", "2026-01-01T12:00:00+24:00",
                      "2026-01-01T12:00:00+01:60", "2026-01-01T12:00:60Z", None, 1):
            with self.subTest(stamp=stamp), self.assertRaises(ObservationError):
                self.evaluate(document(), eq(), stamp)
        for end in ("2026-01-01T12:00:00Z", "2026-01-01T11:00:00Z"):
            doc = document()
            doc["valid_until"] = end
            with self.assertRaises(ObservationError):
                seal_observation(doc)

    def test_closed_objects_missing_and_extra_fields(self):
        base = seal_observation(document())
        for route in ((), ("subject",), ("source",), ("assertions", 0), ("links", 0), ("receipts",), ("integrity",)):
            for mode in ("extra", "missing"):
                doc = copy.deepcopy(base)
                target = doc
                for part in route:
                    target = target[part]
                if mode == "extra":
                    target["PRIVATE-SENTINEL"] = "DO-NOT-PRINT"
                else:
                    del target[next(iter(target))]
                errors = validate_observation(doc)
                self.assertTrue(errors)
                self.assertNotIn("PRIVATE-SENTINEL", str(errors))
                self.assertNotIn("DO-NOT-PRINT", str(errors))

    def test_source_paths_revision_and_subject(self):
        for path in ("/absolute", "../escape", "a/../b", "a//b", "a/./b", "a/", "C:/file", "a\\b", "a\x00b"):
            doc = document()
            doc["source"]["path"] = path
            with self.subTest(path=path), self.assertRaises(ObservationError):
                seal_observation(doc)
        for epoch in (True, -1, "1", 1.0):
            doc = document()
            doc["subject"]["configuration_epoch"] = epoch
            with self.assertRaises(ObservationError):
                seal_observation(doc)
        for revision in ("A" * 40, "a" * 39, "g" * 40):
            doc = document()
            doc["source"]["revision"] = revision
            with self.assertRaises(ObservationError):
                seal_observation(doc)

    def test_assertion_invariants_and_pointer_escaping(self):
        for path in ("a", "/a~", "/a~2b", "/a/*", "/a[0]", "#/a"):
            doc = document()
            doc["assertions"][0]["path"] = path
            with self.subTest(path=path), self.assertRaises(ObservationError):
                seal_observation(doc)
        for path in ("", "/", "/a~0b", "/a~1b", "/a~01b", "/tools/0/enabled"):
            doc = document()
            doc["assertions"][0]["path"] = path
            self.assertEqual(self.evaluate(doc, eq(path=path))["result"], "true")
        doc = document()
        doc["assertions"].append(copy.deepcopy(doc["assertions"][0]))
        with self.assertRaises(ObservationError):
            seal_observation(doc)
        for status, has_value in (("known", False), ("unknown", True), ("invalid", True), ("unavailable", True)):
            doc = document()
            doc["assertions"][0]["status"] = status
            if not has_value:
                del doc["assertions"][0]["value"]
            with self.assertRaises(ObservationError):
                seal_observation(doc)

    def test_non_json_values_and_surrogates(self):
        for value in (1.0, float("nan"), float("inf"), 9007199254740992, -9007199254740992,
                      (1,), b"bytes", {1: "value"}, "\ud800", {"\udfff": 1}, object()):
            with self.subTest(kind=type(value)), self.assertRaises(ObservationError):
                seal_observation(document(value))
        for value in (-9007199254740991, 9007199254740991, "\U0001f600"):
            self.assertEqual(self.evaluate(document(value), eq(value))["result"], "true")

    def test_strict_raw_parser(self):
        for raw in (b'{"x":1,"x":2}', b'{"x":1,"\\u0078":2}', b'NaN', b'Infinity', b'-Infinity',
                    b'1.0', b'1e0', b'9007199254740992', b'1' * 5000,
                    b'\xff', b'\xef\xbb\xbf{}', b'{}{}', b'[]', b'null', b'{', b'"\\ud800"'):
            with self.subTest(raw=raw[:25]), self.assertRaises(ObservationError):
                load_observation(raw)
        with self.assertRaises(ObservationError):
            load_observation("{}")

    def test_size_depth_cycles_nodes_and_assertion_limits(self):
        for raw in (b" " * 1048577, b"[" * 5000 + b"]" * 5000):
            with self.assertRaises(ObservationError):
                load_observation(raw)
        cycle = []
        cycle.append(cycle)
        for value in (cycle, [None] * 10001, "x" * 1048576):
            with self.assertRaises(ObservationError):
                seal_observation(document(value))
        doc = document()
        doc["assertions"] = [dict(doc["assertions"][0], path=f"/{i}") for i in range(512)]
        self.assertEqual(validate_observation(seal_observation(doc)), [])
        doc["assertions"].append(dict(doc["assertions"][0], path="/512"))
        with self.assertRaises(ObservationError):
            seal_observation(doc)

    def test_expression_rejection_including_dominated_operands(self):
        bad = ({"all": []}, {"any": []}, {"not": eq()}, {"eq": {"path": "/a"}},
               {"eq": {"path": "/a", "value": 1, "extra": 1}}, {"exists": {"path": "/a", "value": 1}},
               {"eq": {"path": "/a", "value": 1.0}}, {"eq": {"path": "/a~2", "value": 1}},
               {"all": [eq()], "any": [eq()]}, [], None)
        for expr in bad:
            with self.subTest(expr=expr), self.assertRaises(ObservationError):
                self.evaluate(document(), {"any": [eq(), expr]})
        for expr in ({"all": [eq()] * 1024},):
            with self.assertRaises(ObservationError):
                self.evaluate(document(), expr)
        expr = eq()
        for _ in range(17):
            expr = {"all": [expr]}
        with self.assertRaises(ObservationError):
            self.evaluate(document(), expr)

    def test_no_reference_dereference_or_schema_dependency(self):
        doc = document()
        doc["assertions"][0]["evidence_ref"] = "https://invalid.example/never-fetch"
        with patch("builtins.open", side_effect=AssertionError("unexpected IO")):
            self.assertEqual(self.evaluate(doc, eq())["result"], "true")

    def test_exact_expression_limits(self):
        self.assertEqual(self.evaluate(document(), {"all": [eq()] * 1023})["result"], "true")
        expression = eq()
        for _ in range(15):
            expression = {"all": [expression]}
        self.assertEqual(self.evaluate(document(), expression)["result"], "true")
        with self.assertRaises(ObservationError):
            self.evaluate(document(), {"all": [expression]})

    def test_exact_serialized_size_limit(self):
        doc = seal_observation(document(""))
        base_size = len(json.dumps(doc, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii"))
        doc["assertions"][0]["value"] = "x" * (1048576 - base_size)
        sealed = seal_observation(doc)
        raw = json.dumps(sealed, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")
        self.assertEqual(len(raw), 1048576)
        self.assertEqual(load_observation(raw), sealed)
        with self.assertRaises(ObservationError):
            load_observation(raw + b" ")
        doc["assertions"][0]["value"] += "x"
        with self.assertRaises(ObservationError):
            seal_observation(doc)

    def test_exact_nodes_and_container_nesting(self):
        def count(value):
            if isinstance(value, dict):
                return 1 + sum(count(child) for child in value.values())
            if isinstance(value, list):
                return 1 + sum(count(child) for child in value)
            return 1

        doc = seal_observation(document([]))
        doc["assertions"][0]["value"] = [None] * (10000 - count(doc))
        sealed = seal_observation(doc)
        self.assertEqual(load_observation(json.dumps(sealed).encode()), sealed)
        doc["assertions"][0]["value"].append(None)
        with self.assertRaises(ObservationError):
            seal_observation(doc)
        nested = None
        # Root, assertions list, assertion object: three containers before value.
        for _ in range(29):
            nested = [nested]
        sealed = seal_observation(document(nested))
        self.assertEqual(load_observation(json.dumps(sealed).encode()), sealed)
        with self.assertRaises(ObservationError):
            seal_observation(document([nested]))

    def test_receipt_and_link_enums(self):
        for name in document()["receipts"]:
            doc = document()
            doc["receipts"][name] = "success"
            with self.assertRaises(ObservationError):
                seal_observation(doc)
        for rel in ("objective", "authorization", "capacity", "capability", "taxonomy", "base120",
                    "factory-admission", "policy", "evaluation"):
            doc = document()
            doc["links"][0]["rel"] = rel
            self.assertEqual(validate_observation(seal_observation(doc)), [])
        doc["links"][0]["rel"] = "aggregate-success"
        with self.assertRaises(ObservationError):
            seal_observation(doc)


if __name__ == "__main__":
    unittest.main()
