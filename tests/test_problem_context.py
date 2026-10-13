"""Synthetic rows; no event prose or human check-in data is published."""
import copy
import hashlib
import json
import unittest

from problem_context import (
    ContextError, COUNCIL, COUNCIL_REVISION, SOURCED, SOURCED_REVISION,
    WICKED, adapt_context, observe_context,
)
from observation import evaluate_observation, validate_observation


def wire(rows):
    return b"".join(json.dumps(row, ensure_ascii=True).encode() + b"\n" for row in rows)


def pin(raw, namespace="fixture:crosswalk"):
    return {"namespace": namespace, "revision": "a" * 40, "path": "rows.jsonl",
            "sha256": hashlib.sha256(raw).hexdigest()}


def rows():
    result = []
    for m in range(1, 8):
        for p in range(1, 15):
            result.append({"millennium": f"M{m}", "millennium_name": "synthetic",
                           "wicked": f"P{p}", "wicked_name": "synthetic",
                           "category": "neither", "sourced": None, "council": None})
    result[0].update(category="sourced_only", sourced={
        "strength": "S2", "evidence": "PRIM", "kernel": "private-sentinel",
        "if_resolved": "private-sentinel", "sources": [
            {"url": "https://example.invalid/source", "kind": "primary", "quote": "private-sentinel"}]})
    result[1].update(category="council_only", council={
        "n_proposers": 1, "proposer_families": ["synthetic"],
        "verdicts": {"STRONG": 1, "PLAUSIBLE": 2, "FORCED": 1, "INVALID": 0},
        "votes": 4, "support": 0.75, "admitted": True,
        "correspondence_model_written": "private-sentinel", "reviewer_reasons": []})
    return result


def ref(namespace, identifier, revision=SOURCED_REVISION):
    return {"namespace": namespace, "revision": revision, "id": identifier}


class ProblemContextTests(unittest.TestCase):
    def setUp(self):
        self.rows = rows()

    def build(self, **overrides):
        raw = wire(self.rows)
        options = {"pin": pin(raw), "expected_pin": pin(raw),
                   "millennium": ref(SOURCED, "M1"), "wicked": ref(WICKED, "P1")}
        options.update(overrides)
        return adapt_context(raw, **options)

    def test_sourced_pair_is_reported_grade_not_verified_dependency(self):
        result = self.build(claim="shared_mathematics")
        self.assertEqual(result["relationship"], "shared_mathematics")
        self.assertEqual(result["basis"], "reported_sourced_grade")
        self.assertEqual(result["claim_check"], "supported_by_record_not_verified")
        self.assertNotIn("private-sentinel", json.dumps(result))
        self.assertEqual(result["crosswalk_ref"]["locator"], "jsonl:1")

    def test_council_only_is_model_analogy_not_sourced_evidence(self):
        result = self.build(wicked=ref(WICKED, "P2"), claim="analogy")
        self.assertEqual(result["basis"], "reported_model_agreement")
        self.assertEqual(result["relationship"], "analogy")
        self.assertIsNone(result["reported_strength"])

    def test_translation_uses_namespace_not_bare_id(self):
        translated = self.build(millennium=ref(COUNCIL, "M2", COUNCIL_REVISION))
        self.assertEqual(translated["pair"]["millennium"], ref(SOURCED, "M1"))
        different = self.build(millennium=ref(COUNCIL, "M1", COUNCIL_REVISION))
        self.assertEqual(different["pair"]["millennium"]["id"], "M7")
        self.assertEqual(different["relationship"], "unknown")
        with self.assertRaises(ContextError):
            self.build(millennium={"namespace": COUNCIL, "id": "M1", "revision": SOURCED_REVISION})

    def test_bare_invalid_or_stale_references_rejected(self):
        for value in ("M1", ref("unknown", "M1"), ref(SOURCED, "M8"),
                      ref(SOURCED, "M1", "main"), ref(SOURCED, "M1", "b" * 40)):
            with self.subTest(value=value), self.assertRaises(ContextError):
                self.build(millennium=value)

    def test_no_link_is_unknown_not_false(self):
        result = self.build(wicked=ref(WICKED, "P14"))
        self.assertEqual(result["relationship"], "unknown")
        self.assertEqual(result["claim_check"], "not_requested")

    def test_unsupported_dependency_validation_and_proof_rejected(self):
        for claim in ("dependency", "proof", "formally_checked_proof", "verified", "validated"):
            with self.subTest(claim=claim), self.assertRaises(ContextError):
                self.build(claim=claim)
        with self.assertRaises(ContextError):
            self.build(wicked=ref(WICKED, "P2"), claim="shared_mathematics")

    def test_s3_does_not_support_proof(self):
        self.rows[0]["sourced"]["strength"] = "S3"
        self.assertEqual(self.build(claim="dependency")["relationship"], "dependency")
        with self.assertRaises(ContextError):
            self.build(claim="proof")

    def test_pins_reject_revision_digest_and_path_mismatch(self):
        for field, value in (("revision", "b" * 40), ("sha256", "0" * 64),
                             ("path", "different.jsonl"), ("namespace", "other:corpus")):
            actual = pin(wire(self.rows))
            actual[field] = value
            with self.subTest(field=field), self.assertRaises(ContextError):
                self.build(pin=actual)
        bad = pin(wire(self.rows))
        bad["sha256"] = "0" * 64
        with self.assertRaises(ContextError):
            self.build(pin=bad, expected_pin=bad)

    def test_duplicate_or_incomplete_crosswalk_rejected(self):
        self.rows[-1] = copy.deepcopy(self.rows[0])
        with self.assertRaises(ContextError):
            self.build()
        self.rows = rows()[:-1]
        with self.assertRaises(ContextError):
            self.build()

    def test_inconsistent_category_strength_or_council_tally_rejected(self):
        mutations = [(0, "category", "both"), (0, "sourced", {"strength": "PROOF"}),
                     (1, "council", {**rows()[1]["council"], "votes": 5}),
                     (1, "council", {**rows()[1]["council"], "admitted": 1})]
        for index, field, value in mutations:
            self.rows = rows()
            self.rows[index][field] = value
            with self.subTest(field=field), self.assertRaises(ContextError):
                self.build()

    def test_strict_json_and_resource_bounds(self):
        for raw in (b'{"a":1,"a":2}', b'{"a":NaN}', b'[' * 40 + b']' * 40,
                    b'\xff', b'{}\n\n', b'x' * (32 * 1024 * 1024 + 1)):
            with self.subTest(size=len(raw)), self.assertRaises(ContextError):
                adapt_context(raw, pin=pin(raw), expected_pin=pin(raw),
                              millennium=ref(SOURCED, "M1"), wicked=ref(WICKED, "P1"))

    def events(self, event_rows=None):
        raw = wire(event_rows or [{"source": "private-sentinel", "line": 1,
            "timestamp": "2020-01-01T00:00:00Z", "text_head": "private-sentinel",
            "problem_ids": ["P1"], "primary": "P1", "validation_status": "verified",
            "sources_count": 99}])
        return {"event_blob": raw, "event_pin": pin(raw, "fixture:events"),
                "expected_event_pin": pin(raw, "fixture:events"), "event_line": 1}

    def test_event_is_historical_reference_not_automatic_taxonomy_join(self):
        result = self.build(**self.events())
        self.assertEqual(result["event"]["reported_timestamp"], "2020-01-01T00:00:00Z")
        self.assertEqual(result["event"]["association"], "caller_selected_not_verified")
        self.assertNotIn("private-sentinel", json.dumps(result))
        self.assertNotIn("validation_status", json.dumps(result))
        self.assertNotIn("sources_count", json.dumps(result))

    def test_event_duplicate_source_line_is_rejected_even_off_selected_row(self):
        duplicate = {"source": "private", "line": 2, "timestamp": None}
        with self.assertRaises(ContextError):
            self.build(**self.events([{"source": "x", "line": 1, "timestamp": None},
                                      duplicate, duplicate]))

    def test_event_options_are_all_or_none(self):
        for field in self.events():
            options = self.events()
            del options[field]
            with self.subTest(field=field), self.assertRaises(ContextError):
                self.build(**options)

    def test_event_line_and_timestamp_validation(self):
        for line in (True, 0, 2):
            with self.subTest(line=line), self.assertRaises(ContextError):
                self.build(**{**self.events(), "event_line": line})
        with self.assertRaises(ContextError):
            self.build(**self.events([{"source": "x", "line": True, "timestamp": None}]))
        for stamp in ("private-sentinel", "2020-01-01", 7):
            with self.subTest(stamp=stamp), self.assertRaises(ContextError):
                self.build(**self.events([{"source": "x", "line": 1, "timestamp": stamp}]))

    def test_observation_does_not_promote_relationship_or_event_freshness(self):
        context = self.build(**self.events())
        document = observe_context(context, observation_id="synthetic:context",
            observed_at="2026-10-12T12:00:00Z", valid_until="2026-10-12T13:00:00Z",
            subject={"agent": "synthetic", "host": "synthetic", "surface": "test",
                     "session_id": "test", "execution_id": "test", "configuration_epoch": 0},
            source={"repository": "fixture:adapter", "revision": "a" * 40, "path": "adapter.py"})
        self.assertEqual(validate_observation(document), [])
        result = evaluate_observation(document,
            {"eq": {"path": "/problem_context/relationship", "value": "shared_mathematics"}},
            at="2026-10-12T12:30:00Z")
        self.assertEqual(result["result"], "unknown")
        self.assertEqual(document["receipts"]["durability"], "not_attempted")
        self.assertEqual(context["event"]["reported_timestamp"], "2020-01-01T00:00:00Z")
        self.assertNotIn("private-sentinel", json.dumps(document))

    def test_observation_rejects_mutated_context(self):
        context = self.build()
        context["relationship"] = "proof"
        with self.assertRaises(ContextError):
            observe_context(context, observation_id="x", observed_at="x", valid_until="x",
                            subject={}, source={})

    def test_all_council_translations_are_explicit(self):
        expected = {"M1": "M7", "M2": "M1", "M3": "M2", "M4": "M4",
                    "M5": "M3", "M6": "M5", "M7": "M6"}
        for source, target in expected.items():
            self.assertEqual(self.build(millennium=ref(COUNCIL, source, COUNCIL_REVISION))
                             ["pair"]["millennium"]["id"], target)

    def test_event_bad_dates_and_offsets_are_rejected(self):
        for stamp in ("2020-02-30T00:00:00Z", "2020-01-01T00:00:00+00:60"):
            with self.subTest(stamp=stamp), self.assertRaises(ContextError):
                self.build(**self.events([{"source": "x", "line": 1, "timestamp": stamp}]))

    def test_sourced_references_must_be_structural_not_just_nonempty(self):
        for source in (None, {}, {"url": "private", "kind": "primary", "quote": "text"}):
            self.rows = rows()
            self.rows[0]["sourced"]["sources"] = [source]
            with self.subTest(source=source), self.assertRaises(ContextError):
                self.build()

    def test_crlf_row_hash_and_escaped_payload(self):
        self.rows[0]["sourced"]["kernel"] = 'escaped "[private]" \\ text'
        raw = wire(self.rows).replace(b"\n", b"\r\n")
        result = adapt_context(raw, pin=pin(raw), expected_pin=pin(raw),
                               millennium=ref(SOURCED, "M1"), wicked=ref(WICKED, "P1"))
        self.assertEqual(result["crosswalk_ref"]["row_sha256"],
                         hashlib.sha256(raw.split(b"\r\n")[0]).hexdigest())

    def test_unknown_event_time_and_rejected_council(self):
        vote = self.rows[1]["council"]
        vote.update(votes=0, support=None, admitted=False)
        vote["verdicts"] = dict.fromkeys(vote["verdicts"], 0)
        self.rows[1]["category"] = "council_rejected"
        result = self.build(wicked=ref(WICKED, "P2"),
                            **self.events([{"source": "x", "line": 1, "timestamp": None}]))
        self.assertEqual(result["event"]["timestamp_status"], "unknown")
        self.assertEqual(result["relationship"], "unknown")

    def test_invalid_pins_and_payload_types_fail_closed(self):
        for value in (None, {}, "main", {**pin(wire(self.rows)), "path": "../secret"},
                      {**pin(wire(self.rows)), "revision": True}):
            with self.subTest(value=value), self.assertRaises(ContextError):
                self.build(pin=value)

    def test_bare_final_cr_is_row_whitespace_not_a_crlf_terminator(self):
        raw = wire(self.rows).rstrip(b"\n") + b"\r"
        result = adapt_context(raw, pin=pin(raw), expected_pin=pin(raw),
                               millennium=ref(SOURCED, "M7"), wicked=ref(WICKED, "P14"))
        self.assertEqual(result["crosswalk_ref"]["row_sha256"],
                         hashlib.sha256(raw.split(b"\n")[-1]).hexdigest())


if __name__ == "__main__":
    unittest.main()
