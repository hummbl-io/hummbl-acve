"""Run one trusted local implementation against the shared offline corpus.

This test harness executes code from the explicitly selected repository root.
Never point it at an untrusted checkout. No URLs, observation source paths or
asserted evidence references are opened. Stdout contains results, not payloads.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib
import importlib.util
import json
from pathlib import Path
import sys


def load_implementation(root: Path, kind: str):
    root = root.resolve(strict=True)
    sys.path.insert(0, str(root))
    if kind == "personal":
        module = importlib.import_module("acve.observation")
        expected = root / "acve" / "observation.py"
    else:
        expected = root / "observation.py"
        spec = importlib.util.spec_from_file_location("enterprise_observation", expected)
        if spec is None or spec.loader is None:
            raise ValueError("implementation unavailable")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    if Path(module.__file__).resolve() != expected.resolve(strict=True):
        raise ValueError("implementation resolved outside selected source")
    return module, expected


def run(root: Path, kind: str, corpus_path: Path) -> dict:
    module, path = load_implementation(root, kind)
    raw = corpus_path.read_bytes()
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("corpus too large")
    corpus = json.loads(raw)
    if corpus.get("format") != "acve-observation-conformance/0.1.0":
        raise ValueError("unsupported corpus")
    rows = []
    seen = set()
    for case in corpus["cases"]:
        identity = case["id"]
        if identity in seen:
            raise ValueError("duplicate conformance case")
        seen.add(identity)
        document = copy.deepcopy(corpus["base"])
        document.update(copy.deepcopy(case["changes"]))
        original = copy.deepcopy(document)
        expected = case["expected"]
        row = {"id": identity}
        try:
            sealed = module.seal_observation(document)
            if document != original:
                raise RuntimeError("seal mutated caller input")
            encoded = json.dumps(sealed, ensure_ascii=True, separators=(",", ":")).encode("ascii")
            loaded = module.load_observation(encoded)
            result = module.evaluate_observation(loaded, copy.deepcopy(case["expression"]), at=case["at"])
            expected_keys = {"format", "observation_id", "observation_sha256", "execution_id", "session_id", "configuration_epoch", "result", "reasons"}
            if set(result) != expected_keys:
                raise RuntimeError("result contract keys differ")
            if result["format"] != "acve-observation-result/0.1.0":
                raise RuntimeError("result version differs")
            if (result["observation_id"] != sealed["observation_id"] or
                    result["observation_sha256"] != sealed["integrity"]["sha256"] or
                    any(result[key] != sealed["subject"][key] for key in ("execution_id", "session_id", "configuration_epoch"))):
                raise RuntimeError("result loses subject or digest binding")
            row.update(accepted=True, outcome=result)
            row["passed"] = not expected.get("error", False) and all(result[key] == value for key, value in expected.items())
        except module.ObservationError:
            row.update(accepted=False, passed=expected.get("error", False))
        except Exception as exc:
            row.update(accepted=False, passed=False, harness_error=type(exc).__name__)
        rows.append(row)
    return {"format": "acve-consumer-conformance/0.1.0", "implementation": kind,
            "implementation_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "corpus_sha256": hashlib.sha256(raw).hexdigest(), "cases": rows,
            "passed": bool(rows) and all(row["passed"] for row in rows)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--kind", choices=("personal", "enterprise"), required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = run(args.root, args.kind, args.corpus)
    except Exception as exc:
        print(json.dumps({"format": "acve-consumer-conformance/0.1.0", "passed": False, "error": type(exc).__name__}))
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
