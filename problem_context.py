"""Offline, reference-only crosswalk adapter. No claims of source authenticity.

Pins are caller-trusted expectations, not signatures. Imported grades and council
votes describe records; they do not validate mathematics, citations, or authority.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime
from typing import Any

from observation import seal_observation

SOURCED = "hummbl:millennium-sourced/1"
COUNCIL = "hummbl:millennium-council/1"
WICKED = "hummbl:wicked-crosswalk/1"
SOURCED_REVISION = "2c6b3081a9be43d64d8bce30f1a826d80886de50"
COUNCIL_REVISION = "af6015697a1f2e21e55a23c07d01e2952593eaa4"
MAPPING_REVISION = "9c18d4212351fc764d846484bc9056cf31acd6b5"
MAPPING_PATH = "docs/research/millennium-wicked-crosswalk/dataset/build_dataset.py"
COUNCIL_TO_SOURCED = {"M1": "M7", "M2": "M1", "M3": "M2", "M4": "M4",
                      "M5": "M3", "M6": "M5", "M7": "M6"}
MAX_BYTES = 32 * 1024 * 1024
MAX_ROW_BYTES = 1024 * 1024
MAX_ROWS = 100000
FORMAT = "acve-problem-context/0.1.0"
_RELATIONS = {"S1": "analogy", "S2": "shared_mathematics", "S3": "dependency"}


class ContextError(ValueError):
    """Fixed reason codes only: never include source prose or local paths."""


def _require(ok: bool, reason: str) -> None:
    if not ok:
        raise ContextError(reason)


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _pin(value: Any) -> None:
    _require(type(value) is dict and set(value) == {"namespace", "revision", "path", "sha256"}, "invalid_pin")
    _require(all(type(item) is str for item in value.values()), "invalid_pin")
    _require(bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9+.-]*:[A-Za-z0-9_./:-]{1,200}", value["namespace"])), "invalid_namespace")
    _require(bool(re.fullmatch(r"[0-9a-f]{40}", value["revision"])), "invalid_revision")
    _require(bool(re.fullmatch(r"[0-9a-f]{64}", value["sha256"])), "invalid_digest")
    path = value["path"]
    _require(len(path) <= 512 and bool(re.fullmatch(r"[A-Za-z0-9_./-]+", path))
             and all(part not in ("", ".", "..") for part in path.split("/")), "invalid_path")


def _json(raw: bytes) -> dict:
    _require(len(raw) <= MAX_ROW_BYTES, "row_size_limit")
    depth = 0
    quoted = escaped = False
    for char in raw:
        if quoted:
            if escaped:
                escaped = False
            elif char == 92:
                escaped = True
            elif char == 34:
                quoted = False
        elif char == 34:
            quoted = True
        elif char in (91, 123):
            depth += 1
            _require(depth <= 32, "depth_limit")
        elif char in (93, 125):
            depth -= 1

    def pairs(entries: list) -> dict:
        result = {}
        for key, item in entries:
            _require(key not in result, "duplicate_json_key")
            result[key] = item
        return result

    def constant(_: str) -> Any:
        raise ContextError("nonfinite_number")

    try:
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=constant)
    except (UnicodeError, ValueError, RecursionError):
        raise ContextError("invalid_json") from None
    _require(type(result) is dict, "expected_row_object")
    pending = [result]
    count = 0
    while pending:
        item = pending.pop()
        count += 1
        _require(count <= 10000, "node_limit")
        if type(item) is dict:
            pending.extend(item.keys())
            pending.extend(item.values())
        elif type(item) is list:
            pending.extend(item)
        elif type(item) is str:
            _require(not any(0xD800 <= ord(c) <= 0xDFFF for c in item), "invalid_unicode")
        elif type(item) is float:
            _require(math.isfinite(item), "nonfinite_number")
    return result


def _rows(raw: bytes, pin: dict, expected: dict) -> list[tuple[dict, dict]]:
    _pin(pin)
    _pin(expected)
    _require(pin == expected, "pin_mismatch")
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, "blob_size_limit")
    _require(_sha(raw) == expected["sha256"], "digest_mismatch")
    _require(raw.count(b"\n") + (not raw.endswith(b"\n")) <= MAX_ROWS, "row_count_limit")
    lines = raw.split(b"\n")
    if lines[-1] == b"":
        lines.pop()
    _require(0 < len(lines) <= MAX_ROWS, "row_count_limit")
    result = []
    for number, line in enumerate(lines, 1):
        # A CR immediately before LF is part of the line terminator, not the row.
        if line.endswith(b"\r") and (number < len(lines) or raw.endswith(b"\n")):
            line = line[:-1]
        _require(bool(line.strip()), "blank_row")
        result.append((_json(line), {**pin, "locator": f"jsonl:{number}", "row_sha256": _sha(line)}))
    return result


def _problem(value: Any, *, wicked: bool = False) -> dict:
    _require(type(value) is dict and set(value) == {"namespace", "revision", "id"}, "invalid_problem_ref")
    _require(all(type(item) is str for item in value.values()), "invalid_problem_ref")
    namespace, revision, identifier = value["namespace"], value["revision"], value["id"]
    if wicked:
        _require(namespace == WICKED and revision == SOURCED_REVISION
                 and identifier in {f"P{i}" for i in range(1, 15)}, "invalid_wicked_ref")
    else:
        _require(identifier in COUNCIL_TO_SOURCED, "invalid_millennium_id")
        _require((namespace, revision) in ((SOURCED, SOURCED_REVISION), (COUNCIL, COUNCIL_REVISION)), "namespace_revision_mismatch")
        if namespace == COUNCIL:
            identifier = COUNCIL_TO_SOURCED[identifier]
    return {"namespace": WICKED if wicked else SOURCED, "revision": SOURCED_REVISION, "id": identifier}


def _grade(row: dict) -> tuple[str | None, bool]:
    _require(set(row) == {"millennium", "millennium_name", "wicked", "wicked_name",
                          "category", "sourced", "council"}, "invalid_crosswalk_fields")
    _require(all(type(row[key]) is str and bool(row[key].strip()) for key in
                 ("millennium_name", "wicked_name")), "invalid_problem_name")
    sourced, council = row["sourced"], row["council"]
    strength = None
    if sourced is not None:
        _require(type(sourced) is dict and set(sourced) == {"strength", "evidence", "kernel", "if_resolved", "sources"}, "invalid_sourced_fields")
        strength = sourced["strength"]
        _require(type(strength) is str and strength in _RELATIONS, "unsupported_strength")
        _require(sourced["evidence"] in ("PRIM", "SEC"), "unsupported_evidence")
        _require(type(sourced["sources"]) is list and bool(sourced["sources"]), "missing_source_references")
        _require(all(type(sourced[key]) is str and bool(sourced[key].strip())
                     for key in ("kernel", "if_resolved")), "invalid_sourced_text")
        for citation in sourced["sources"]:
            _require(type(citation) is dict and set(citation) == {"url", "kind", "quote"}, "invalid_source_reference")
            _require(all(type(value) is str and bool(value.strip()) for value in citation.values()), "invalid_source_reference")
            _require(bool(re.fullmatch(r"https?://[^\s]+", citation["url"])), "invalid_source_url")
    admitted = False
    if council is not None:
        _require(type(council) is dict and set(council) == {"n_proposers", "proposer_families", "verdicts", "votes", "support", "admitted", "correspondence_model_written", "reviewer_reasons"}, "invalid_council_fields")
        tally = council["verdicts"]
        _require(type(tally) is dict and set(tally) == {"STRONG", "PLAUSIBLE", "FORCED", "INVALID"}, "invalid_votes")
        _require(all(type(n) is int and 0 <= n <= 4 for n in tally.values()), "invalid_votes")
        votes = sum(tally.values())
        _require(type(council["votes"]) is int and council["votes"] == votes and votes <= 4, "invalid_votes")
        support = (tally["STRONG"] + tally["PLAUSIBLE"]) / votes if votes else None
        _require((support is None and council["support"] is None) or
                 (support is not None and type(council["support"]) in (int, float)
                  and council["support"] == round(support, 2)), "inconsistent_support")
        admitted = support is not None and support >= 0.75
        _require(type(council["admitted"]) is bool and council["admitted"] == admitted, "inconsistent_admission")
    category = ("both" if admitted else "sourced_only") if sourced is not None else (
        "council_only" if admitted else "council_rejected" if council is not None else "neither")
    _require(row["category"] == category, "inconsistent_category")
    return strength, admitted


def _event(raw: bytes, pin: dict, expected: dict, line: int) -> dict:
    records = _rows(raw, pin, expected)
    _require(type(line) is int and 1 <= line <= len(records), "invalid_event_line")
    seen = set()
    for row, _ in records:
        _require(type(row.get("source")) is str and bool(row["source"].strip())
                 and type(row.get("line")) is int and row["line"] >= 1, "invalid_event_key")
        key = row["source"], row["line"]
        _require(key not in seen, "duplicate_event_key")
        seen.add(key)
    row, reference = records[line - 1]
    timestamp = row.get("timestamp")
    if timestamp is not None:
        _require(type(timestamp) is str and len(timestamp) <= 64 and bool(re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", timestamp)), "invalid_event_timestamp")
        if not timestamp.endswith("Z"):
            _require(int(timestamp[-5:-3]) <= 23 and int(timestamp[-2:]) <= 59, "invalid_event_timestamp")
        try:
            datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError:
            raise ContextError("invalid_event_timestamp") from None
    return {"ref": reference, "reported_timestamp": timestamp,
            "timestamp_status": "reported" if timestamp is not None else "unknown",
            "association": "caller_selected_not_verified"}


def adapt_context(crosswalk: bytes, *, pin: dict, expected_pin: dict,
                  millennium: dict, wicked: dict, claim: str = "context",
                  event_blob: bytes | None = None, event_pin: dict | None = None,
                  expected_event_pin: dict | None = None, event_line: int | None = None) -> dict:
    """Validate a complete 98-pair snapshot and select one source-qualified pair."""
    m, w = _problem(millennium), _problem(wicked, wicked=True)
    records = _rows(crosswalk, pin, expected_pin)
    index = {}
    for row, reference in records:
        _require(type(row.get("millennium")) is str and type(row.get("wicked")) is str, "invalid_pair")
        key = row["millennium"], row["wicked"]
        _require(key not in index, "duplicate_pair")
        strength, admitted = _grade(row)
        index[key] = row, reference, strength, admitted
    _require(set(index) == {(f"M{i}", f"P{j}") for i in range(1, 8) for j in range(1, 15)}, "incomplete_crosswalk")
    selected, reference, strength, admitted = index[m["id"], w["id"]]
    relationship = _RELATIONS[strength] if strength is not None else "analogy" if admitted else "unknown"
    rank = {"unknown": 0, "analogy": 1, "shared_mathematics": 2, "dependency": 3}
    _require(type(claim) is str and claim in ("context", "analogy", "shared_mathematics", "dependency"), "unsupported_claim")
    _require(claim == "context" or rank[claim] <= rank[relationship], "unsupported_claim")
    event_options = (event_blob, event_pin, expected_event_pin, event_line)
    _require(all(x is None for x in event_options) or all(x is not None for x in event_options), "incomplete_event_input")
    event = None
    if event_blob is not None and event_pin is not None and expected_event_pin is not None and event_line is not None:
        event = _event(event_blob, event_pin, expected_event_pin, event_line)
    result = {"format": FORMAT, "pair": {"millennium": m, "wicked": w},
              "input_millennium": dict(millennium), "crosswalk_ref": reference,
              "mapping_ref": {"repository": "hummbl-io/agents", "revision": MAPPING_REVISION, "path": MAPPING_PATH},
              "category": selected["category"], "relationship": relationship,
              "reported_strength": strength, "council_admitted": admitted,
              "basis": "reported_sourced_grade" if strength else "reported_model_agreement" if admitted else "not_found",
              "requested_claim": claim,
              "claim_check": "not_requested" if claim == "context" else "supported_by_record_not_verified",
              "event": event, "proof_status": "not_assessed", "runtime_status": "not_assessed"}
    result["context_sha256"] = _sha(_canonical(result))
    return result


def observe_context(context: dict, **envelope: Any) -> dict:
    """Observe local context inspection, not source truth or historical execution."""
    _require(type(context) is dict and context.get("format") == FORMAT, "invalid_context")
    _require(context.get("context_sha256") == _sha(_canonical(
        {key: value for key, value in context.items() if key != "context_sha256"})), "context_digest_mismatch")
    _require(context.get("relationship") in ("unknown", *_RELATIONS.values()), "invalid_context")
    reference = "urn:sha256:" + context["context_sha256"]
    assertions = [{"path": "/problem_context/relationship", "status": "known", "basis": "inferred",
                   "value": context["relationship"], "evidence_ref": reference},
                  {"path": "/problem_context/proof", "status": "unknown", "basis": "inferred", "evidence_ref": reference},
                  {"path": "/problem_context/runtime", "status": "unknown", "basis": "inferred", "evidence_ref": reference}]
    links = [{"rel": "evaluation", "namespace": FORMAT, "id": reference,
              "revision": context["context_sha256"]}]
    for value in context["pair"].values():
        links.append({"rel": "taxonomy", **value})
    return seal_observation({**envelope, "format": "acve-observation/0.1.0",
        "assertions": assertions, "links": links,
        "receipts": {"invocation": "succeeded", "transport": "not_attempted",
                     "durability": "not_attempted", "evaluation": "not_attempted"}})
