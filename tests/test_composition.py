"""Synthetic schema, integrity, and lossless-import contracts; no live targets."""

import base64
import copy
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from composition import (
    MAX_SOURCE_BYTES, VERSION, evaluate_facts, import_record, import_records,
    profile_schema, restore_record,
)
from reconciliation import ReconciliationError, SourceRecord, validate
from tools.reconcile_acve import main, snapshot


# Deliberately small native test contracts. Pinned real schemas and all native
# records are checked separately by the CLI; these fixtures contain no fleet data.
NATIVE_SCHEMA = {
    "type": "object", "required": ["id", "schema_version", "affected"],
    "properties": {"id": {"type": "string"}, "schema_version": {"type": "string"},
                   "affected": {"type": "array", "minItems": 1}},
}
SCHEMAS = {"fleet": NATIVE_SCHEMA, "upstream": NATIVE_SCHEMA}


def native(dialect="fleet", document=None):
    if document is None:
        if dialect == "fleet":
            document = {"schema_version": "1.0.0", "id": "ACVE-2099-00001",
                        "affected": [{"harness": {"name": "synthetic"},
                                      "permissions": {"requires_any": ["exec", "fs_write"]}}],
                        "notes": "synthetic private annotation", "withdrawn": None}
        else:
            document = {"schema_version": "avr/1.0.0", "id": "ACVE-2099-00001",
                        "status": "draft", "affected": [{"unit": "configuration",
                        "configuration": {"config_sha256": ["b" * 64],
                                          "require": [{"path": "synthetic", "op": "exists"}],
                                          "window": {"fixed_at": "2099-01-01T00:00:00Z"}}}]}
    return SourceRecord("synthetic/" + dialect, "a" * 40, "records/ACVE-2099-00001.json",
                        dialect, (json.dumps(document, ensure_ascii=False, indent=2) + "\r\n").encode("utf-8"))


class ExampleSchemaTests(unittest.TestCase):
    def test_checked_in_example_matches_profile_and_checksum(self):
        path = Path(__file__).parents[1] / "contracts" / "examples" / "synthetic-composition.json"
        example = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(validate(example, profile_schema()), [])
        raw = base64.b64decode(example["source"]["bytes_base64"], validate=True)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), example["source"]["bytes_sha256"])


class ImportContractTests(unittest.TestCase):
    def test_both_dialects_roundtrip_exact_bytes_and_metadata(self):
        for dialect in SCHEMAS:
            item = native(dialect)
            envelope = import_record(item, NATIVE_SCHEMA)
            self.assertEqual(envelope["schema_version"], VERSION)
            self.assertEqual(validate(envelope, profile_schema()), [])
            self.assertEqual(restore_record(envelope, NATIVE_SCHEMA), item)
            self.assertEqual(base64.b64decode(envelope["source"]["bytes_base64"]), item.raw)

    def test_import_is_deterministic_and_does_not_mutate_input(self):
        item = native()
        before = item.document()
        self.assertEqual(import_record(item, NATIVE_SCHEMA), import_record(item, NATIVE_SCHEMA))
        self.assertEqual(item.document(), before)

    def test_unicode_bom_whitespace_and_annotations_survive(self):
        item = native(document={**native().document(), "notes": "caf\u00e9 \u03bb", "unknown_annotation": [1, None]})
        raw = b"\xef\xbb\xbf" + item.raw + b"\t \n"
        item = SourceRecord(item.source, item.revision, item.path, item.dialect, raw)
        self.assertEqual(restore_record(import_record(item, NATIVE_SCHEMA), NATIVE_SCHEMA).raw, raw)

    def test_cross_source_collision_is_two_envelopes_not_an_alias(self):
        envelopes = import_records([native(), native("upstream")], SCHEMAS)
        self.assertEqual(len(envelopes), 2)
        self.assertEqual(envelopes[0]["identity"]["id"], envelopes[1]["identity"]["id"])
        self.assertNotEqual(envelopes[0]["identity"]["namespace"], envelopes[1]["identity"]["namespace"])

    def test_same_source_duplicate_and_empty_import_are_errors(self):
        for items in ([], [native(), native()]):
            with self.assertRaises(ReconciliationError):
                import_records(items, SCHEMAS)

    def test_unknown_dialect_missing_schema_and_version_are_errors(self):
        item = native()
        bad = SourceRecord(item.source, item.revision, item.path, "unknown", item.raw)
        with self.assertRaises(ReconciliationError):
            import_record(bad, NATIVE_SCHEMA)
        with self.assertRaises(ReconciliationError):
            import_records([item], {})
        with self.assertRaises(ReconciliationError):
            import_record(native(document={**item.document(), "schema_version": "2.0.0"}), NATIVE_SCHEMA)

    def test_invalid_native_schema_record_is_not_imported(self):
        with self.assertRaises(ReconciliationError):
            import_record(native(document={"schema_version": "1.0.0"}), NATIVE_SCHEMA)

    def test_raw_source_limit(self):
        item = native()
        oversized = SourceRecord(item.source, item.revision, item.path, item.dialect,
                                 item.raw + b" " * MAX_SOURCE_BYTES)
        with self.assertRaises(ReconciliationError):
            import_record(oversized, NATIVE_SCHEMA)

    def test_duplicate_json_keys_rejected(self):
        item = native()
        bad = SourceRecord(item.source, item.revision, item.path, item.dialect,
                           b'{"id":"ACVE-2099-00001","id":"ACVE-2099-00002"}')
        with self.assertRaises(ReconciliationError):
            import_record(bad, NATIVE_SCHEMA)

    def test_missing_fleet_status_is_not_published(self):
        self.assertEqual(import_record(native(), NATIVE_SCHEMA)["lifecycle"], {"state": "unspecified"})

    def test_withdrawn_timestamp_is_preserved_without_reformatting(self):
        stamp = "2099-01-01T05:00:00+05:00"
        item = native(document={**native().document(), "withdrawn": stamp})
        self.assertEqual(import_record(item, NATIVE_SCHEMA)["lifecycle"],
                         {"state": "withdrawn", "withdrawn_at": stamp})

    def test_empty_withdrawal_is_ambiguous_and_rejected(self):
        with self.assertRaises(ReconciliationError):
            import_record(native(document={**native().document(), "withdrawn": ""}), NATIVE_SCHEMA)

    def test_all_upstream_lifecycle_states_preserved(self):
        for state in ("draft", "published", "withdrawn", "rejected"):
            item = native("upstream", {**native("upstream").document(), "status": state})
            self.assertEqual(import_record(item, NATIVE_SCHEMA)["lifecycle"], {"state": state})


class BindingContractTests(unittest.TestCase):
    def setUp(self):
        self.envelope = import_record(native(), NATIVE_SCHEMA)

    def assert_rejected(self, envelope):
        with self.assertRaises(ReconciliationError):
            restore_record(envelope, NATIVE_SCHEMA)

    def test_checksum_mutation_rejected(self):
        self.envelope["source"]["bytes_sha256"] = "0" * 64
        self.assert_rejected(self.envelope)

    def test_byte_mutation_rejected(self):
        self.envelope["source"]["bytes_base64"] = base64.b64encode(b"{}").decode("ascii")
        self.assert_rejected(self.envelope)

    def test_identity_and_lifecycle_mutations_rejected(self):
        for key, value in (("identity", {"namespace": "synthetic/fleet", "id": "ACVE-2099-00002"}),
                           ("lifecycle", {"state": "published"})):
            changed = copy.deepcopy(self.envelope)
            changed[key] = value
            self.assert_rejected(changed)

    def test_and_to_or_is_schema_valid_but_binding_invalid(self):
        children = self.envelope["expression"]["any"][0]["all"]
        self.envelope["expression"] = {"any": children}
        self.assertEqual(validate(self.envelope, profile_schema()), [])
        self.assert_rejected(self.envelope)

    def test_dropped_constraint_rejected(self):
        self.envelope["expression"]["any"][0]["all"].pop()
        self.assert_rejected(self.envelope)

    def test_pointer_or_dialect_substitution_rejected(self):
        for field, value in (("pointer", "/affected/0/goal"), ("dialect", "upstream/avr/1.0.0")):
            changed = copy.deepcopy(self.envelope)
            changed["expression"]["any"][0]["all"][0]["native"][field] = value
            self.assert_rejected(changed)

    def test_bad_base64_and_noncanonical_padding_rejected(self):
        for value in ("%%%%", "a===", "eyB9==", "e31=", "e31=\n"):
            changed = copy.deepcopy(self.envelope)
            changed["source"]["bytes_base64"] = value
            # e31= has nonzero unused pad bits but decodes to {}, like e30=.
            changed["source"]["bytes_sha256"] = hashlib.sha256(b"{}").hexdigest()
            self.assert_rejected(changed)

    def test_unknown_fields_operator_purpose_and_profile_rejected(self):
        variants = [{**self.envelope, "extra": True}, {**self.envelope, "purpose": "production"},
                    {**self.envelope, "schema_version": "acve-composition/1.0.0"},
                    {**self.envelope, "expression": {"not": []}},
                    {**self.envelope, "expression": {"all": [], "any": []}}]
        for envelope in variants:
            self.assert_rejected(envelope)

    def test_namespace_delimiter_and_unpinned_revision_rejected(self):
        for value in ("bad::namespace", "Name With Spaces", "synthetic/fleet\n", ""):
            changed = copy.deepcopy(self.envelope)
            changed["identity"]["namespace"] = value
            self.assert_rejected(changed)
        self.envelope["source"]["revision"] = "main"
        self.assert_rejected(self.envelope)

    def test_resource_bounds_and_cycles_rejected_before_schema_recursion(self):
        deep = {"all": []}
        for _ in range(17):
            deep = {"any": [deep]}
        cyclic = {"all": []}
        cyclic["all"].append(cyclic)
        for expr in (deep, cyclic, {"any": [{"all": []}] * 4097}):
            changed = copy.deepcopy(self.envelope)
            changed["expression"] = expr
            self.assert_rejected(changed)

    def test_paths_are_metadata_never_opened(self):
        self.envelope["source"]["path"] = "../../synthetic-do-not-open.json"
        # This field is declared provenance, not an authorized filesystem target.
        self.assertEqual(restore_record(self.envelope, NATIVE_SCHEMA).path,
                         "../../synthetic-do-not-open.json")

    def test_self_consistent_replacement_is_not_authenticated(self):
        document = native().document()
        document["notes"] = "Changed annotation with a recomputed checksum"
        raw = json.dumps(document).encode("utf-8")
        self.envelope["source"]["bytes_base64"] = base64.b64encode(raw).decode("ascii")
        self.envelope["source"]["bytes_sha256"] = hashlib.sha256(raw).hexdigest()
        # Integrity checks cannot reject a self-consistent replacement unless
        # the caller separately pins/authenticates the expected source bytes.
        self.assertEqual(restore_record(self.envelope, NATIVE_SCHEMA).raw, raw)


class LogicAndCliTests(unittest.TestCase):
    def test_checked_in_example_is_synthetic_and_roundtrips(self):
        path = Path(__file__).resolve().parents[1] / "contracts/examples/synthetic-composition.json"
        envelope = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(envelope["identity"]["namespace"], "example.invalid/synthetic")
        original = restore_record(envelope, NATIVE_SCHEMA)
        self.assertEqual(import_record(original, NATIVE_SCHEMA), envelope)

    def test_three_values_and_empty_operators(self):
        envelope = import_record(native(), NATIVE_SCHEMA)
        self.assertIsNone(evaluate_facts(envelope, NATIVE_SCHEMA, {}))
        for a, b, want in ((True, True, True), (True, False, False), (True, None, None),
                           (False, None, False)):
            self.assertIs(evaluate_facts(envelope, NATIVE_SCHEMA,
                          {"/affected/0/harness": a, "/affected/0/permissions": b}), want)
        for item, want in ((native(document={**native().document(), "affected": [{"notes": "only"}]}), True),
                           (native("upstream", {**native("upstream").document(),
                            "affected": [{"unit": "configuration", "configuration": {}}]}), False)):
            self.assertIs(evaluate_facts(import_record(item, NATIVE_SCHEMA), NATIVE_SCHEMA, {}), want)

    def test_upstream_hash_still_bypasses_window(self):
        envelope = import_record(native("upstream"), NATIVE_SCHEMA)
        base = "/affected/0/configuration/"
        self.assertTrue(evaluate_facts(envelope, NATIVE_SCHEMA,
                        {base + "config_sha256": True, base + "window": False}))

    def test_cli_composition_summary_never_emits_payload(self):
        inputs = [([native("upstream")], NATIVE_SCHEMA, {}), ([native()], NATIVE_SCHEMA, {})]
        with patch("tools.reconcile_acve.snapshot", side_effect=inputs), patch("builtins.print") as output:
            code = main(["--upstream-root", ".", "--upstream-ref", "a" * 40,
                         "--fleet-root", ".", "--fleet-ref", "a" * 40, "--check-composition"])
        self.assertEqual(code, 1)
        report = json.loads(output.call_args.args[0])
        imported = report["composition_import"]
        self.assertEqual(imported["profile"], VERSION)
        self.assertEqual(len(imported["records"]), 2)
        self.assertTrue(all(row["exact_byte_roundtrip"] for row in imported["records"]))
        self.assertNotIn("bytes_base64", output.call_args.args[0])
        self.assertNotIn("synthetic private annotation", output.call_args.args[0])
        self.assertFalse(report["ready_for_cutover"])

    def test_unknown_snapshot_dialect_does_not_run_git(self):
        with patch("tools.reconcile_acve.git_bytes") as call:
            with self.assertRaises(ReconciliationError):
                snapshot(Path("synthetic"), "a" * 40, "unknown")
            call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
