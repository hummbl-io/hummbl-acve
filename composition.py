"""Lossless, review-only ACVE imports. Not a live configuration matcher.

The envelope is mutable JSON; integrity is CHECKED on use, not guaranteed by
an immutable Python object. Checksums bind bytes but do not authenticate them.
No native record, declared path, predicate, URL, or schema reference is executed.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
from pathlib import Path

from reconciliation import (
    ReconciliationError, SourceRecord, evaluate, normalize, strict_json, validate,
)


VERSION = "acve-composition/0.1.0-draft"
TAGS = {"fleet": "fleet/1.0.0", "upstream": "upstream/avr/1.0.0"}
SCHEMA_PATH = Path(__file__).resolve().parent / "contracts/acve-composition-0.1.0-draft.schema.json"
MAX_SOURCE_BYTES = 1024 * 1024
MAX_NODES = 4096
MAX_DEPTH = 16


def profile_schema() -> dict:
    return strict_json(SCHEMA_PATH.read_bytes())


def _bounded_expression(expression: dict) -> None:
    """Bound work before the recursive schema validator; reject DAG cycles too."""
    pending = [(expression, 0)]
    count = 0
    while pending:
        node, depth = pending.pop()
        count += 1
        if count > MAX_NODES or depth > MAX_DEPTH:
            raise ReconciliationError("expression resource limit exceeded")
        if not isinstance(node, dict) or len(node) != 1:
            raise ReconciliationError("expression must contain exactly one operator")
        key, value = next(iter(node.items()))
        if key == "native":
            if not isinstance(value, dict):
                raise ReconciliationError("native leaf must be an object")
        elif key in ("all", "any") and isinstance(value, list):
            if len(value) > MAX_NODES:
                raise ReconciliationError("expression resource limit exceeded")
            pending.extend((child, depth + 1) for child in value)
        else:
            raise ReconciliationError("unknown expression operator")


def _typed(expression: dict, dialect: str) -> dict:
    if "atom" in expression:
        return {"native": {"dialect": TAGS[dialect], "pointer": expression["atom"]}}
    key = next(iter(expression))
    return {key: [_typed(child, dialect) for child in expression[key]]}


def _untyped(expression: dict) -> dict:
    if "native" in expression:
        return {"atom": expression["native"]["pointer"]}
    key = next(iter(expression))
    return {key: [_untyped(child) for child in expression[key]]}


def _lifecycle(document: dict, dialect: str) -> dict:
    if dialect == "upstream":
        return {"state": document["status"]}
    withdrawn = document.get("withdrawn")
    if withdrawn is not None:
        if not isinstance(withdrawn, str) or not withdrawn:
            raise ReconciliationError("ambiguous fleet withdrawal timestamp")
        # Preserve spelling; calendar/time-zone semantics are not inferred.
        return {"state": "withdrawn", "withdrawn_at": withdrawn}
    return {"state": "unspecified"}


def _document(item: SourceRecord, native_schema: dict) -> dict:
    if item.dialect not in TAGS:
        raise ReconciliationError("unsupported native dialect")
    if not isinstance(item.raw, bytes) or len(item.raw) > MAX_SOURCE_BYTES:
        raise ReconciliationError("source byte limit exceeded or wrong byte type")
    document = item.document()
    if validate(document, native_schema):
        raise ReconciliationError("native schema validation failed")
    return document


def import_record(item: SourceRecord, native_schema: dict) -> dict:
    """Return a deterministic envelope; never modify or relabel native data."""
    document = _document(item, native_schema)
    envelope = {
        "schema_version": VERSION,
        "purpose": "review-only",
        "identity": {"namespace": item.source, "id": document["id"]},
        "source": {
            "dialect": TAGS[item.dialect], "revision": item.revision,
            "path": item.path, "encoding": "base64",
            "bytes_base64": base64.b64encode(item.raw).decode("ascii"),
            "bytes_sha256": hashlib.sha256(item.raw).hexdigest(),
        },
        "lifecycle": _lifecycle(document, item.dialect),
        "expression": _typed(normalize(document, item.dialect), item.dialect),
    }
    restore_record(envelope, native_schema)
    return envelope


def restore_record(envelope: dict, native_schema: dict) -> SourceRecord:
    """Validate shape AND source binding; return the exact original bytes.

This does not access source.path or retrieve revision from any remote. Callers
must supply the trusted native schema and independently authenticate provenance.
"""
    if not isinstance(envelope, dict):
        raise ReconciliationError("envelope must be an object")
    _bounded_expression(envelope.get("expression"))
    if validate(envelope, profile_schema()):
        raise ReconciliationError("composition schema validation failed")
    source = envelope["source"]
    encoded = source["bytes_base64"]
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ReconciliationError("invalid source base64") from exc
    if base64.b64encode(raw).decode("ascii") != encoded:
        raise ReconciliationError("noncanonical source base64")
    if hashlib.sha256(raw).hexdigest() != source["bytes_sha256"]:
        raise ReconciliationError("source byte checksum mismatch")
    dialect = next(key for key, tag in TAGS.items() if tag == source["dialect"])
    identity = envelope["identity"]
    item = SourceRecord(identity["namespace"], source["revision"], source["path"], dialect, raw)
    document = _document(item, native_schema)
    if identity["id"] != document["id"]:
        raise ReconciliationError("identity differs from native record")
    if envelope["lifecycle"] != _lifecycle(document, dialect):
        raise ReconciliationError("lifecycle differs from native record")
    expected = _typed(normalize(document, dialect), dialect)
    if envelope["expression"] != expected:
        raise ReconciliationError("expression differs from canonical native import")
    return item


def import_records(items: list[SourceRecord], schemas: dict[str, dict]) -> list[dict]:
    """Reject same-source duplicate IDs; preserve cross-source ID collisions."""
    if not items:
        raise ReconciliationError("empty import inventory")
    seen = set()
    result = []
    for item in items:
        if item.dialect not in schemas:
            raise ReconciliationError("missing native schema")
        envelope = import_record(item, schemas[item.dialect])
        identity = (envelope["identity"]["namespace"], envelope["identity"]["id"])
        if identity in seen:
            raise ReconciliationError("duplicate source-qualified identity")
        seen.add(identity)
        result.append(envelope)
    return result


def evaluate_facts(envelope: dict, native_schema: dict, facts: dict[str, bool | None]) -> bool | None:
    """Evaluate caller-supplied facts for ONE verified record, not a fleet.

Keys are native source pointers within this envelope. Do not reuse a fact map
across records: identical pointers can name entirely different constraints.
"""
    restore_record(envelope, native_schema)
    return evaluate(_untyped(envelope["expression"]), facts)
