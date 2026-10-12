"""Offline observation contract 0.1.0; independent enterprise implementation.

No references are fetched. Digests bind content, not provenance or authority.
Limits count JSON values (not object keys), with the root container at depth one.
"""

import hashlib
import json
import re
from datetime import datetime

FORMAT = "acve-observation/0.1.0"
ALGORITHM = "acve-observation-json/0.1.0"
MAX_BYTES = 1048576
MAX_DEPTH = 32
MAX_NODES = 10000
MAX_ASSERTIONS = 512
SAFE_INTEGER = 9007199254740991
_STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:[Zz]|[+-][0-9]{2}:[0-9]{2})\Z")


class ObservationError(ValueError):
    """Bounded, value-free validation diagnostics."""

    def __init__(self, path, reason):
        self.path = path
        self.reason = reason
        self.errors = [f"{path}: {reason}"]
        super().__init__(self.errors[0])


def _fail(path, reason):
    raise ObservationError(path, reason)


def _string(value, path):
    if type(value) is not str or not value.strip():
        _fail(path, "expected_nonempty_string")


def _closed(value, fields, path):
    if type(value) is not dict or set(value) != set(fields):
        _fail(path, "invalid_object_fields")


def _choice(value, choices, path):
    if type(value) is not str or value not in choices:
        _fail(path, "invalid_choice")


def _profile(value):
    """Bound arbitrary caller-owned objects before serialization or copying."""
    nodes = 0
    size = 0

    def visit(item, depth):
        nonlocal nodes, size
        nodes += 1
        if nodes > MAX_NODES:
            _fail("$", "node_limit")
        kind = type(item)
        if kind in (dict, list) and depth > MAX_DEPTH:
            _fail("$", "depth_limit")
        if kind is str:
            if len(item) > MAX_BYTES:
                _fail("$", "size_limit")
            if any(0xD800 <= ord(c) <= 0xDFFF for c in item):
                _fail("$", "lone_surrogate")
            size += len(json.dumps(item, ensure_ascii=True))
        elif item is None:
            size += 4
        elif kind is bool:
            size += 4 if item else 5
        elif kind is int:
            if not -SAFE_INTEGER <= item <= SAFE_INTEGER:
                _fail("$", "unsafe_integer")
            size += len(str(item))
        elif kind in (dict, list):
            if len(item) > MAX_NODES:
                _fail("$", "node_limit")
            size += 2 + max(0, len(item) - 1)
            if kind is dict:
                for key, child in item.items():
                    if type(key) is not str:
                        _fail("$", "non_string_key")
                    # Keys contribute bytes, but are not JSON value nodes.
                    visit(key, depth)
                    nodes -= 1
                    size += 1
                    visit(child, depth + 1)
            else:
                for child in item:
                    visit(child, depth + 1)
        else:
            _fail("$", "unsupported_json_type")
        if size > MAX_BYTES:
            _fail("$", "size_limit")

    visit(value, 1)


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True,
                      separators=(",", ":"), allow_nan=False).encode("ascii")


def _timestamp(value, path):
    if type(value) is not str or len(value) > MAX_BYTES or not _STAMP.fullmatch(value):
        _fail(path, "invalid_timestamp")
    # datetime accepts offsets beyond RFC3339's minute/hour ranges.
    if value[-1:] not in ("Z", "z"):
        if int(value[-5:-3]) > 23 or int(value[-2:]) > 59:
            _fail(path, "invalid_timestamp")
    try:
        parsed = datetime.fromisoformat(value.upper().replace("Z", "+00:00"))
    except ValueError:
        _fail(path, "invalid_timestamp")
    # Preserve all fractional digits: datetime alone truncates after six and
    # can collapse distinct freshness boundaries. Integer UTC seconds also
    # avoid overflow at year 0001/9999 when applying an offset.
    seconds = (parsed.toordinal() * 86400 + parsed.hour * 3600
               + parsed.minute * 60 + parsed.second - int(parsed.utcoffset().total_seconds()))
    fraction = re.search(r"\.([0-9]+)", value)
    return seconds, fraction[1].rstrip("0") if fraction else ""


def _pointer(value, path):
    if type(value) is not str or (value and not value.startswith("/")):
        _fail(path, "invalid_pointer")
    if re.search(r"~(?![01])", value) or any(c in value for c in "*[]"):
        _fail(path, "invalid_pointer")


def _validate(document, *, digest=True):
    _profile(document)
    _closed(document, ("format", "observation_id", "observed_at", "valid_until",
                       "subject", "source", "assertions", "links", "receipts", "integrity"), "$")
    _choice(document["format"], (FORMAT,), "$/format")
    _string(document["observation_id"], "$/observation_id")
    start = _timestamp(document["observed_at"], "$/observed_at")
    end = _timestamp(document["valid_until"], "$/valid_until")
    if start >= end:
        _fail("$/valid_until", "invalid_interval")
    subject = document["subject"]
    names = ("agent", "host", "surface", "session_id", "execution_id")
    _closed(subject, (*names, "configuration_epoch"), "$/subject")
    for name in names:
        _string(subject[name], "$/subject/" + name)
    if type(subject["configuration_epoch"]) is not int or subject["configuration_epoch"] < 0:
        _fail("$/subject/configuration_epoch", "expected_nonnegative_integer")
    source = document["source"]
    _closed(source, ("repository", "revision", "path"), "$/source")
    for name in source:
        _string(source[name], "$/source/" + name)
    repository = source["repository"]
    qualified = re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository)
    namespace = re.fullmatch(r"[A-Za-z][A-Za-z0-9+.-]*:[^\s]+", repository)
    if not qualified and not namespace:
        _fail("$/source/repository", "invalid_repository")
    if not re.fullmatch(r"[0-9a-f]{40}", source["revision"]):
        _fail("$/source/revision", "invalid_revision")
    path = source["path"]
    if (any(p in ("", ".", "..") for p in path.split("/"))
            or "\\" in path or ":" in path or any(ord(c) < 32 for c in path)):
        _fail("$/source/path", "invalid_repository_path")
    assertions = document["assertions"]
    if type(assertions) is not list or len(assertions) > MAX_ASSERTIONS:
        _fail("$/assertions", "invalid_assertions")
    seen = set()
    for index, entry in enumerate(assertions):
        loc = f"$/assertions/{index}"
        if type(entry) is not dict:
            _fail(loc, "expected_object")
        fields = ("path", "status", "basis", "evidence_ref")
        _closed(entry, (*fields, "value") if entry.get("status") == "known" else fields, loc)
        _pointer(entry["path"], loc + "/path")
        if entry["path"] in seen:
            _fail(loc + "/path", "duplicate_pointer")
        seen.add(entry["path"])
        _choice(entry["status"], ("known", "unknown", "invalid", "unavailable"), loc + "/status")
        _choice(entry["basis"], ("observed", "configured", "inferred"), loc + "/basis")
        _string(entry["evidence_ref"], loc + "/evidence_ref")
    if type(document["links"]) is not list:
        _fail("$/links", "expected_array")
    for index, link in enumerate(document["links"]):
        loc = f"$/links/{index}"
        _closed(link, ("rel", "namespace", "id", "revision"), loc)
        _choice(link["rel"], ("objective", "authorization", "capacity", "capability", "taxonomy",
                              "base120", "factory-admission", "policy", "evaluation"), loc + "/rel")
        for name in ("namespace", "id", "revision"):
            _string(link[name], loc + "/" + name)
    receipts = document["receipts"]
    _closed(receipts, ("invocation", "transport", "durability", "evaluation"), "$/receipts")
    for name in receipts:
        _choice(receipts[name], ("succeeded", "failed", "unknown", "not_attempted"), "$/receipts/" + name)
    integrity = document["integrity"]
    _closed(integrity, ("algorithm", "sha256"), "$/integrity")
    _choice(integrity["algorithm"], (ALGORITHM,), "$/integrity/algorithm")
    if type(integrity["sha256"]) is not str or not re.fullmatch(r"[0-9a-f]{64}", integrity["sha256"]):
        _fail("$/integrity/sha256", "invalid_sha256")
    if digest and integrity["sha256"] != _digest(document):
        _fail("$/integrity/sha256", "digest_mismatch")


def _digest(document):
    return hashlib.sha256(_canonical({k: v for k, v in document.items() if k != "integrity"})).hexdigest()


def validate_observation(document: dict) -> list[str]:
    """Return the first error; diagnostics never include caller-provided values."""
    try:
        _validate(document)
    except ObservationError as exc:
        return exc.errors
    return []


def seal_observation(document: dict) -> dict:
    """Deep copy and seal; existing integrity must have valid metadata shape."""
    _profile(document)
    if type(document) is not dict:
        _fail("$", "expected_object")
    result = json.loads(_canonical(document))
    if "integrity" not in result:
        result["integrity"] = {"algorithm": ALGORITHM, "sha256": "0" * 64}
    _validate(result, digest=False)
    result["integrity"]["sha256"] = _digest(result)
    return result


def load_observation(raw: bytes) -> dict:
    """Strict UTF-8 JSON parser with a pre-decode nesting guard."""
    if type(raw) is not bytes:
        _fail("$", "expected_bytes")
    if len(raw) > MAX_BYTES:
        _fail("$", "size_limit")
    # Brackets inside quoted strings do not affect nesting. This scan prevents
    # the stdlib decoder from reaching its recursion limit on hostile input.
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
            if depth > MAX_DEPTH:
                _fail("$", "depth_limit")
        elif char in (93, 125):
            depth -= 1

    def pairs(entries):
        result = {}
        for key, value in entries:
            if key in result:
                _fail("$", "duplicate_key")
            result[key] = value
        return result

    def integer(value):
        if len(value.lstrip("-")) > 16:
            _fail("$", "unsafe_integer")
        result = int(value)
        if not -SAFE_INTEGER <= result <= SAFE_INTEGER:
            _fail("$", "unsafe_integer")
        return result

    def forbidden(_):
        _fail("$", "unsupported_number")

    try:
        document = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs,
                              parse_int=integer, parse_float=forbidden, parse_constant=forbidden)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        _fail("$", "invalid_json")
    _validate(document)
    return document


def _expression(expression):
    _profile(expression)
    count = 0

    def visit(node, depth):
        nonlocal count
        count += 1
        if count > 1024 or depth > 16:
            _fail("$/expression", "expression_limit")
        if type(node) is not dict or len(node) != 1:
            _fail("$/expression", "invalid_expression")
        op, operand = next(iter(node.items()))
        if op in ("all", "any"):
            if type(operand) is not list or not operand:
                _fail("$/expression", "expected_nonempty_array")
            for child in operand:
                visit(child, depth + 1)
        elif op in ("eq", "exists"):
            _closed(operand, ("path", "value"), "$/expression")
            _pointer(operand["path"], "$/expression/path")
            if op == "exists" and type(operand["value"]) is not bool:
                _fail("$/expression/value", "expected_boolean")
        else:
            _fail("$/expression", "unknown_operator")

    visit(expression, 1)


def evaluate_observation(document: dict, expression: dict, *, at: str) -> dict:
    """Evaluate all leaves using three-valued logic and explicit freshness."""
    _validate(document)
    _expression(expression)
    now = _timestamp(at, "$/at")
    freshness = set()
    if now < _timestamp(document["observed_at"], "$/observed_at"):
        freshness.add("not_yet_valid")
    if now >= _timestamp(document["valid_until"], "$/valid_until"):
        freshness.add("expired")
    reasons = set()
    facts = {entry["path"]: entry for entry in document["assertions"]}

    def visit(node):
        op, operand = next(iter(node.items()))
        if op in ("all", "any"):
            values = [visit(child) for child in operand]
            dominant = False if op == "all" else True
            if any(value is dominant for value in values):
                return dominant
            return None if any(value is None for value in values) else not dominant
        limitations = set(freshness)
        fact = facts.get(operand["path"])
        if fact is None:
            limitations.add("missing_evidence")
        else:
            if fact["basis"] != "observed":
                limitations.add("non_observed_evidence")
            if fact["status"] != "known":
                limitations.add(fact["status"] + "_evidence")
        reasons.update(limitations)
        if limitations:
            return None
        if op == "exists":
            return operand["value"]
        # Canonical encoding provides recursive type-aware JSON equality,
        # including booleans nested inside arrays or objects.
        return _canonical(fact["value"]) == _canonical(operand["value"])

    result = visit(expression)
    subject = document["subject"]
    return {"format": "acve-observation-result/0.1.0",
            "observation_id": document["observation_id"],
            "observation_sha256": document["integrity"]["sha256"],
            "execution_id": subject["execution_id"], "session_id": subject["session_id"],
            "configuration_epoch": subject["configuration_epoch"],
            "result": "unknown" if result is None else "true" if result else "false",
            "reasons": sorted(reasons)}
