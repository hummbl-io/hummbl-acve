"""Synthetic contract tests. No private records, live tools, or network calls."""

import copy
import hashlib
from itertools import product
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from reconciliation import (
    ReconciliationError, SourceRecord, atom_paths, check_boolean_structure,
    evaluate, normalize, reconcile, strict_json, validate,
)
from tools.reconcile_acve import main, snapshot


SCHEMA = {
    "type": "object", "required": ["id", "schema_version", "affected"],
    "properties": {
        "id": {"type": "string", "pattern": "^ACVE-[0-9]{4}-[0-9]{4,}$"},
        "schema_version": {"type": "string"},
        "affected": {"type": "array", "minItems": 1, "items": {"type": "object"}},
    },
}
PIN = "a" * 40


def fleet(clauses=None):
    return {"id": "ACVE-2099-00001", "schema_version": "1.0.0",
            "affected": clauses if clauses is not None else [
                {"harness": {"name": "synthetic"}, "permissions": {"requires_any": ["exec"]}}
            ]}


def upstream(conf=None):
    return {"id": "ACVE-2099-00001", "schema_version": "avr/1.0.0", "status": "draft",
            "affected": [{"unit": "configuration", "configuration": conf if conf is not None else {
                "config_sha256": ["b" * 64],
                "require": [{"path": "synthetic", "op": "eq", "value": True}],
                "window": {"introduced_at": "2099-01-01T00:00:00Z"},
            }}]}


def source(doc, dialect="fleet", name="synthetic-fleet"):
    return SourceRecord(name, PIN, "records/" + doc["id"] + ".json", dialect,
                        json.dumps(doc, indent=2).encode())


class BooleanContractTests(unittest.TestCase):
    def test_fleet_truth_table_preserves_conjunction(self):
        expr = normalize(fleet(), "fleet")
        for a, b in product((False, True), repeat=2):
            self.assertEqual(evaluate(expr, {"/affected/0/harness": a, "/affected/0/permissions": b}), a and b)

    def test_deliberate_and_to_or_mutant_is_rejected(self):
        record = fleet()
        expr = normalize(record, "fleet")
        mutant = {"any": expr["any"][0]["all"]}
        self.assertEqual(check_boolean_structure(record, "fleet", mutant)["status"], "fail")

    def test_dropped_constraint_mutant_is_rejected(self):
        mutant = {"atom": "/affected/0/harness"}
        self.assertEqual(check_boolean_structure(fleet(), "fleet", mutant)["status"], "fail")

    def test_outer_or_and_inner_and(self):
        record = fleet([{"harness": {"name": "synthetic"}, "permissions": {}}, {"goal": {}}])
        expr = normalize(record, "fleet")
        for a, b, c in product((False, True), repeat=3):
            facts = dict(zip(atom_paths(expr), (a, b, c)))
            self.assertEqual(evaluate(expr, facts), (a and b) or c)
        self.assertEqual(check_boolean_structure(record, "fleet", expr)["assignments"], 8)

    def test_upstream_hash_bypasses_predicate_window_only_as_in_source(self):
        record = upstream()
        expr = normalize(record, "upstream")
        for h, p, w in product((False, True), repeat=3):
            facts = dict(zip(atom_paths(expr), (h, p, w)))
            self.assertEqual(evaluate(expr, facts), h or (p and w))
        self.assertEqual(check_boolean_structure(record, "upstream", expr)["status"], "pass")

    def test_moving_window_outside_hash_branch_is_rejected(self):
        record = upstream()
        h, p, w = [{"atom": x} for x in atom_paths(normalize(record, "upstream"))]
        mutant = {"all": [{"any": [h, p]}, w]}
        self.assertEqual(check_boolean_structure(record, "upstream", mutant)["status"], "fail")

    def test_component_branch_is_not_rewritten_as_configuration(self):
        record = upstream()
        record["affected"] = [{"unit": "component", "component": {"kind": "tool", "name": "synthetic"}}]
        self.assertEqual(atom_paths(normalize(record, "upstream")), ["/affected/0/component"])

    def test_tool_binding_and_permission_any_group_stay_atomic(self):
        record = fleet([{"tools": [{"name": "one"}, {"name": "two"}],
                         "permissions": {"requires_any": ["exec", "fs_write"]}}])
        self.assertEqual(atom_paths(normalize(record, "fleet")), ["/affected/0/tools", "/affected/0/permissions"])

    def test_notes_are_preserved_but_not_boolean_constraints(self):
        record = fleet([{"notes": "synthetic annotation only"}])
        before = copy.deepcopy(record)
        self.assertTrue(evaluate(normalize(record, "fleet"), {}))
        self.assertEqual(record, before)

    def test_empty_upstream_config_is_false_not_universal_match(self):
        self.assertFalse(evaluate(normalize(upstream({}), "upstream"), {}))

    def test_unknown_is_not_false(self):
        expr = normalize(fleet(), "fleet")
        self.assertIsNone(evaluate(expr, {}))
        self.assertIsNone(evaluate(expr, {"/affected/0/harness": True}))
        self.assertIs(evaluate(expr, {"/affected/0/harness": False}), False)

    def test_three_valued_truth_tables(self):
        a, b = {"atom": "a"}, {"atom": "b"}
        for left, right in product((False, True, None), repeat=2):
            facts = {"a": left, "b": right}
            expected_and = False if left is False or right is False else None if left is None or right is None else True
            expected_or = True if left is True or right is True else None if left is None or right is None else False
            self.assertIs(evaluate({"all": [a, b]}, facts), expected_and)
            self.assertIs(evaluate({"any": [a, b]}, facts), expected_or)

    def test_budget_exhaustion_is_unchecked(self):
        record = upstream({"require": [{"path": str(i), "op": "exists"} for i in range(17)]})
        result = check_boolean_structure(record, "upstream", normalize(record, "upstream"))
        self.assertEqual(result["status"], "unchecked")
        self.assertEqual(result["assignments"], 0)

    def test_unknown_facets_versions_and_units_fail_closed(self):
        bad = [fleet([{"surprise": {}}]), {**fleet(), "schema_version": "2.0.0"},
               {**upstream(), "affected": [{"unit": "surprise"}]}]
        for record in bad:
            with self.assertRaises(ReconciliationError):
                normalize(record, "upstream" if record["schema_version"].startswith("avr") else "fleet")

    def test_malformed_expressions_and_facts_are_errors(self):
        for expr, facts in [({"not": []}, {}), ({"all": [], "any": []}, {}),
                            ({"atom": "a"}, {"a": 1})]:
            with self.assertRaises(ReconciliationError):
                evaluate(expr, facts)


class PreservationTests(unittest.TestCase):
    def test_source_qualified_collision_keeps_both_records(self):
        items = [source(fleet()), source(upstream(), "upstream", "synthetic-upstream")]
        report = reconcile(items, {"fleet": SCHEMA, "upstream": SCHEMA})
        self.assertEqual(report["record_count"], 2)
        self.assertEqual(len(report["id_collisions"]), 1)
        self.assertEqual(len(report["id_collisions"][0]["members"]), 2)
        self.assertFalse(report["ready_for_cutover"])
        self.assertFalse(report["leaf_semantics_verified"])

    def test_duplicate_within_source_is_error_not_overwrite(self):
        item = source(fleet())
        with self.assertRaises(ReconciliationError):
            reconcile([item, item], {"fleet": SCHEMA})

    def test_bytes_metadata_and_lifecycle_not_rewritten(self):
        doc = fleet()
        doc.update(withdrawn="2099-01-02T00:00:00Z", notes="synthetic private note",
                   aliases=["TEST-1"], classification={"test": ["x"]})
        item = source(doc)
        raw = item.raw
        report = reconcile([item], {"fleet": SCHEMA})
        self.assertEqual(item.raw, raw)
        self.assertEqual(item.document(), doc)
        self.assertEqual(report["records"][0]["source_bytes_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(report["records"][0]["lifecycle"], "withdrawn")
        self.assertNotIn("synthetic private note", json.dumps(report))

    def test_fleet_missing_status_not_silently_promoted_to_published(self):
        report = reconcile([source(fleet())], {"fleet": SCHEMA})
        self.assertEqual(report["records"][0]["lifecycle"], "unspecified")

    def test_invalid_native_record_is_rejected(self):
        record = fleet()
        record["affected"] = []
        with self.assertRaises(ReconciliationError):
            reconcile([source(record)], {"fleet": SCHEMA})

    def test_normalization_does_not_modify_source(self):
        for record, dialect in [(fleet(), "fleet"), (upstream(), "upstream")]:
            before = copy.deepcopy(record)
            normalize(record, dialect)
            self.assertEqual(record, before)


class SchemaAndJsonTests(unittest.TestCase):
    def test_duplicate_keys_and_nonfinite_constants_rejected(self):
        for raw in (b'{"id":1,"id":2}', b'{"x":NaN}', b'{"x":Infinity}', b'{"x":1e999}'):
            with self.assertRaises(ReconciliationError):
                strict_json(raw)

    def test_local_ref_and_closed_object(self):
        schema = {"$defs": {"number": {"type": "integer", "minimum": 1}},
                  "type": "object", "required": ["n"], "properties": {"n": {"$ref": "#/$defs/number"}},
                  "additionalProperties": False}
        self.assertEqual(validate({"n": 1}, schema), [])
        for bad in ({}, {"n": True}, {"n": 0}, {"n": 1, "extra": 2}):
            self.assertTrue(validate(bad, schema))

    def test_unsupported_schema_and_remote_ref_rejected(self):
        for schema in ({"not": {}}, {"$ref": "https://invalid.example/schema"}, {"$ref": "#/$defs/missing"}):
            with self.assertRaises(ReconciliationError):
                validate({}, schema)

    def test_oneof_and_type_aware_enum(self):
        self.assertTrue(validate(True, {"enum": [1]}))
        self.assertTrue(validate([True], {"enum": [[1]]}))
        self.assertTrue(validate(1, {"oneOf": [{"type": "number"}, {"type": "integer"}]}))

    def test_string_array_numeric_limits(self):
        self.assertTrue(validate("ab", {"type": "string", "minLength": 3}))
        self.assertTrue(validate([1, 2], {"type": "array", "maxItems": 1}))
        self.assertTrue(validate(2, {"type": "number", "maximum": 1}))


class CliBoundaryTests(unittest.TestCase):
    def test_requires_full_pinned_commit_without_running_git(self):
        with patch("tools.reconcile_acve.git_bytes") as call:
            for ref in ("main", "HEAD", "abc123", "a" * 39):
                with self.assertRaises(ReconciliationError):
                    snapshot(Path("synthetic"), ref, "fleet")
            call.assert_not_called()

    def test_snapshot_reads_git_objects_not_worktree_files(self):
        raw = json.dumps(fleet()).encode()
        with patch("tools.reconcile_acve.git_bytes", side_effect=[
            b"commit\n", json.dumps(SCHEMA).encode(),
            b"docs/schemas/acve/records/ACVE-2099-00001.json\n", raw,
        ]) as call:
            items, schema, meta = snapshot(Path("synthetic"), PIN, "fleet")
        self.assertEqual(items[0].raw, raw)
        self.assertEqual(meta["revision"], PIN)
        self.assertEqual(schema, SCHEMA)
        self.assertIn(PIN + ":docs/schemas/acve/records/ACVE-2099-00001.json", call.call_args.args)

    def test_empty_inventory_is_error(self):
        with patch("tools.reconcile_acve.git_bytes", side_effect=[b"commit\n", b"{}", b""]):
            with self.assertRaises(ReconciliationError):
                snapshot(Path("synthetic"), PIN, "fleet")

    def test_cli_collision_exit_is_hold_not_success(self):
        inputs = [([source(upstream(), "upstream", "synthetic-upstream")], SCHEMA, {}),
                  ([source(fleet())], SCHEMA, {})]
        with patch("tools.reconcile_acve.snapshot", side_effect=inputs), patch("builtins.print") as output:
            code = main(["--upstream-root", ".", "--upstream-ref", PIN, "--fleet-root", ".", "--fleet-ref", PIN])
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(output.call_args.args[0])["ready_for_cutover"])


if __name__ == "__main__":
    unittest.main()
