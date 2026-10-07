"""Offline, review-only ACVE reconciliation. Not a deployment matcher.

Preserves source records and their Boolean structure. Leaf evaluation remains
dialect-specific and OUT OF SCOPE. No canonical ACVE namespace is assigned.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from dataclasses import dataclass
from itertools import product
from typing import Any


PROFILE = "acve-reconciliation/0.1.0-draft"
DIALECTS = {"fleet": "1.0.0", "upstream": "avr/1.0.0"}
FACETS = ("harness", "model", "tools", "config", "permissions", "goal")


class ReconciliationError(ValueError):
    """Invalid or unsupported input; never interpret this as a non-match."""


def strict_json(raw: bytes) -> Any:
    """Reject ambiguous duplicate keys and non-JSON NaN/Infinity constants."""
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ReconciliationError("duplicate JSON key")
            result[key] = value
        return result

    def constant(_value):
        raise ReconciliationError("non-finite JSON constant")

    def number(value):
        result = float(value)
        if not math.isfinite(result):
            raise ReconciliationError("JSON number exceeds finite numeric domain")
        return result

    try:
        return json.loads(raw, object_pairs_hook=pairs, parse_constant=constant, parse_float=number)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ReconciliationError("invalid or ambiguous JSON") from exc


def validate(instance: Any, schema: dict) -> list[str]:
    """A documented JSON Schema subset, with local $defs/$ref support.

format is annotation-only, as in the default Draft 2020-12 vocabulary.
Unsupported assertion keywords fail closed. This is NOT a full JSON Schema
implementation or evidence of interoperability with arbitrary schemas.
"""
    annotations = {"$schema", "$id", "$comment", "title", "description",
                   "default", "examples", "format"}
    assertions = {"type", "required", "properties", "additionalProperties",
                  "enum", "const", "pattern", "minimum", "maximum",
                  "minLength", "maxLength", "minItems", "maxItems", "items",
                  "oneOf", "anyOf", "allOf", "$defs", "$ref"}

    def check_schema(node):
        if isinstance(node, bool):
            return
        if not isinstance(node, dict):
            raise ReconciliationError("schema node is not an object or boolean")
        if set(node) - annotations - assertions:
            raise ReconciliationError("unsupported schema assertion keyword")
        if "$ref" in node:
            ref = node["$ref"]
            if not isinstance(ref, str) or not ref.startswith("#/$defs/"):
                raise ReconciliationError("only direct local $defs references are supported")
            name = ref.removeprefix("#/$defs/")
            if "/" in name or name not in schema.get("$defs", {}):
                raise ReconciliationError("unresolved local schema reference")
        for key in ("properties", "$defs"):
            for child in node.get(key, {}).values():
                check_schema(child)
        for key in ("items", "additionalProperties"):
            if key in node:
                check_schema(node[key])
        for key in ("oneOf", "anyOf", "allOf"):
            for child in node.get(key, []):
                check_schema(child)

    def equal(a, b):
        # JSON equality must not conflate true with 1, including inside lists.
        if isinstance(a, bool) or isinstance(b, bool):
            return type(a) is type(b) and a == b
        if isinstance(a, dict) and isinstance(b, dict):
            return a.keys() == b.keys() and all(equal(a[k], b[k]) for k in a)
        if isinstance(a, list) and isinstance(b, list):
            return len(a) == len(b) and all(equal(x, y) for x, y in zip(a, b))
        return a == b

    def walk(value, node, path, depth=0):
        if depth > 100:
            raise ReconciliationError("schema recursion limit exceeded")
        if isinstance(node, bool):
            return [] if node else [path + ": false schema"]
        errors = []
        if "$ref" in node:
            target = schema["$defs"][node["$ref"].removeprefix("#/$defs/")]
            errors.extend(walk(value, target, path, depth + 1))
        kinds = node.get("type", [])
        kinds = [kinds] if isinstance(kinds, str) else kinds
        predicates = {
            "object": isinstance(value, dict), "array": isinstance(value, list),
            "string": isinstance(value, str), "boolean": isinstance(value, bool),
            "null": value is None,
            "number": isinstance(value, (int, float)) and not isinstance(value, bool),
            "integer": (isinstance(value, (int, float)) and not isinstance(value, bool)
                        and value % 1 == 0),
        }
        if kinds and not any(predicates.get(kind, False) for kind in kinds):
            return errors + [path + ": wrong type"]
        for key in ("enum", "const"):
            if key in node:
                choices = node[key] if key == "enum" else [node[key]]
                if not any(equal(value, choice) for choice in choices):
                    errors.append(path + ": " + key + " mismatch")
        for key in ("oneOf", "anyOf", "allOf"):
            if key in node:
                passed = sum(not walk(value, child, path, depth + 1) for child in node[key])
                valid = {"oneOf": passed == 1, "anyOf": passed > 0,
                         "allOf": passed == len(node[key])}[key]
                if not valid:
                    errors.append(path + ": " + key + " mismatch")
        if isinstance(value, dict):
            for key in node.get("required", []):
                if key not in value:
                    errors.append(path + "." + key + ": missing")
            for key, child in value.items():
                child_schema = node.get("properties", {}).get(key, node.get("additionalProperties", True))
                errors.extend(walk(child, child_schema, path + "." + key, depth + 1))
        if isinstance(value, list):
            for i, child in enumerate(value):
                errors.extend(walk(child, node.get("items", True), f"{path}[{i}]", depth + 1))
        if isinstance(value, str) and "pattern" in node and not re.search(node["pattern"], value):
            errors.append(path + ": pattern mismatch")
        for kind, low, high in ((str, "minLength", "maxLength"), (list, "minItems", "maxItems")):
            if isinstance(value, kind):
                if low in node and len(value) < node[low]:
                    errors.append(path + ": " + low + " violated")
                if high in node and len(value) > node[high]:
                    errors.append(path + ": " + high + " violated")
        if predicates["number"]:
            if "minimum" in node and value < node["minimum"]:
                errors.append(path + ": minimum violated")
            if "maximum" in node and value > node["maximum"]:
                errors.append(path + ": maximum violated")
        return errors

    check_schema(schema)
    return walk(instance, schema, "$")


def atom(pointer: str) -> dict:
    # Source pointers bind complete constraints; tool predicates are not split
    # across distinct tools. Values are deliberately not interpreted here.
    return {"atom": pointer}


def normalize(record: dict, dialect: str) -> dict:
    """Preserve outer OR, inner AND, and upstream hash-vs-predicate branches."""
    if dialect not in DIALECTS or record.get("schema_version") != DIALECTS[dialect]:
        raise ReconciliationError("unsupported source dialect/version")
    clauses = record.get("affected")
    if not isinstance(clauses, list) or not clauses:
        raise ReconciliationError("nonempty affected array required")
    alternatives = []
    for i, clause in enumerate(clauses):
        prefix = f"/affected/{i}"
        if not isinstance(clause, dict):
            raise ReconciliationError("affected clause must be an object")
        if dialect == "fleet":
            if set(clause) - set(FACETS) - {"notes"}:
                raise ReconciliationError("unsupported fleet facet")
            # Omitted facets are unconstrained. Retain each present facet in
            # one AND branch; even an empty clause retains its original TRUE.
            alternatives.append({"all": [atom(prefix + "/" + facet)
                                         for facet in FACETS if facet in clause]})
        elif clause.get("unit") == "component":
            if set(clause) != {"unit", "component"} or not isinstance(clause["component"], dict):
                raise ReconciliationError("invalid component branch")
            alternatives.append(atom(prefix + "/component"))
        elif clause.get("unit") == "configuration":
            if set(clause) != {"unit", "configuration"} or not isinstance(clause["configuration"], dict):
                raise ReconciliationError("invalid configuration branch")
            conf = clause["configuration"]
            if set(conf) - {"config_sha256", "require", "window"}:
                raise ReconciliationError("unsupported configuration constraint")
            options = []
            base = prefix + "/configuration"
            if conf.get("config_sha256"):
                options.append(atom(base + "/config_sha256"))
            if "require" in conf:
                if not isinstance(conf["require"], list) or not conf["require"]:
                    raise ReconciliationError("require must be a nonempty array")
                requirements = [atom(base + f"/require/{j}") for j in range(len(conf["require"]))]
                if conf.get("window"):
                    requirements.append(atom(base + "/window"))
                options.append({"all": requirements})
            # Empty upstream configuration has no matching branch, not TRUE.
            alternatives.append({"any": options})
        else:
            raise ReconciliationError("unsupported affected unit")
    return {"any": alternatives}


def atom_paths(expression: dict) -> list[str]:
    if "atom" in expression:
        return [expression["atom"]]
    key = "all" if "all" in expression else "any"
    return [path for child in expression[key] for path in atom_paths(child)]


def evaluate(expression: dict, facts: dict[str, bool | None]) -> bool | None:
    """Strong Kleene logic over supplied facts, NOT live configuration matching.

None means unknown; False means this expression is false under these facts,
not that a deployment is safe. Empty AND=True; empty OR=False.
"""
    if not isinstance(expression, dict) or len(expression) != 1:
        raise ReconciliationError("expression must have exactly one operator")
    key, value = next(iter(expression.items()))
    if key == "atom":
        if not isinstance(value, str):
            raise ReconciliationError("atom must name a source pointer")
        result = facts.get(value)
        if result is not None and type(result) is not bool:
            raise ReconciliationError("fact must be true, false, or unknown")
        return result
    if key not in ("all", "any") or not isinstance(value, list):
        raise ReconciliationError("unsupported expression")
    results = [evaluate(child, facts) for child in value]
    decisive = False if key == "all" else True
    if decisive in [result for result in results if result is not None]:
        return decisive
    if None in results:
        return None
    return key == "all"


def source_boolean(record: dict, dialect: str, facts: dict[str, bool]) -> bool:
    """Separate Boolean oracle over source clauses; deliberately no normalize()."""
    hits = []
    for i, clause in enumerate(record["affected"]):
        base = f"/affected/{i}"
        if dialect == "fleet":
            hit = True
            for facet in FACETS:
                if facet in clause:
                    hit = hit and facts[base + "/" + facet]
            hits.append(hit)
        elif clause["unit"] == "component":
            hits.append(facts[base + "/component"])
        else:
            conf = clause["configuration"]
            base += "/configuration"
            hashed = bool(conf.get("config_sha256")) and facts.get(base + "/config_sha256", False)
            constrained = False
            if "require" in conf:
                constrained = all(facts[base + f"/require/{j}"] for j in range(len(conf["require"])))
                if conf.get("window"):
                    constrained = constrained and facts[base + "/window"]
            hits.append(hashed or constrained)
    return any(hits)


def check_boolean_structure(record: dict, dialect: str, expression: dict, max_atoms=16) -> dict:
    """Exhaustive finite Boolean check. Over budget is UNCHECKED, never PASS."""
    paths = sorted(set(atom_paths(expression)))
    # Include the source's leaves too, so a dropped constraint cannot evade
    # the comparison by disappearing from the candidate expression.
    paths = sorted(set(paths) | set(atom_paths(normalize(record, dialect))))
    if len(paths) > max_atoms:
        return {"status": "unchecked", "reason": "atom-budget", "atoms": len(paths), "assignments": 0}
    checked = 0
    for bits in product((False, True), repeat=len(paths)):
        facts = dict(zip(paths, bits))
        checked += 1
        if source_boolean(record, dialect, facts) != evaluate(expression, facts):
            return {"status": "fail", "atoms": len(paths), "assignments": checked,
                    "counterexample": facts}
    return {"status": "pass", "atoms": len(paths), "assignments": checked}


@dataclass(frozen=True)
class SourceRecord:
    source: str
    revision: str
    path: str
    dialect: str
    raw: bytes

    def document(self) -> dict:
        value = strict_json(self.raw)
        if not isinstance(value, dict):
            raise ReconciliationError("record must be a JSON object")
        return value


def reconcile(records: list[SourceRecord], schemas: dict[str, dict]) -> dict:
    """Return a sanitized review manifest, never a merged vulnerability feed."""
    report = {"profile": PROFILE, "purpose": "review-only", "ready_for_cutover": False,
              "leaf_semantics_verified": False, "deployment_matching_performed": False,
              "records": [], "id_collisions": [], "issues": []}
    identities = set()
    by_id = {}
    for item in records:
        doc = item.document()
        errors = validate(doc, schemas[item.dialect])
        if errors:
            raise ReconciliationError(item.source + ": native schema errors: " + "; ".join(errors))
        if not isinstance(doc.get("id"), str) or not re.fullmatch(r"ACVE-\d{4}-\d{4,}", doc["id"]):
            raise ReconciliationError("invalid ACVE identifier")
        identity = item.source + "::" + doc["id"]
        if identity in identities:
            raise ReconciliationError("duplicate ID inside one source")
        identities.add(identity)
        before = copy.deepcopy(doc)
        expression = normalize(doc, item.dialect)
        check = check_boolean_structure(doc, item.dialect, expression)
        if doc != before:
            raise ReconciliationError("normalization mutated source")
        lifecycle = doc.get("status", "withdrawn" if doc.get("withdrawn") else "unspecified")
        report["records"].append({
            "identity": identity, "id": doc["id"], "source": item.source,
            "revision": item.revision, "path": item.path,
            "source_bytes_sha256": hashlib.sha256(item.raw).hexdigest(),
            "dialect": item.dialect, "lifecycle": lifecycle,
            "native_schema": "pass", "boolean_structure": check,
            "source_preserved": True,
        })
        by_id.setdefault(doc["id"], []).append(identity)
        if check["status"] != "pass":
            report["issues"].append({"identity": identity, "code": "boolean-structure-not-passed"})
    for record_id, members in sorted(by_id.items()):
        if len(members) > 1:
            report["id_collisions"].append({"id": record_id, "members": members,
                                           "disposition": "preserve-separately; review-required"})
    report["record_count"] = len(records)
    report["boolean_assignments_checked"] = sum(x["boolean_structure"]["assignments"] for x in report["records"])
    report["input_schemas"] = {key: "supported-subset; format-annotation-only" for key in schemas}
    return report
