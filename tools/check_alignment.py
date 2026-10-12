"""Check two explicitly trusted local ACVE checkouts against one shared contract.

Offline/read-only. Invokes each consumer in a separate isolated Python process.
Exit 0: contract bytes and tested semantics agree; 1: drift or test failure;
2: invalid input or unavailable implementation. No migration or safety claim.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
CORPUS = "conformance/observation-v0.1.0.json"


def digest(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def strict_json(raw):
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError('report_or_corpus_limit')
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('duplicate_key')
            result[key] = value
        return result
    try:
        return json.loads(raw, object_pairs_hook=pairs)
    except RecursionError:
        raise ValueError('report_nesting_limit') from None


def verify_report(report, root, kind, returncode, corpus_path=None):
    """Recompute completeness, bindings and oracle success outside the child."""
    fields = {'format', 'implementation', 'implementation_sha256', 'corpus_sha256', 'cases', 'passed'}
    if type(report) is not dict or set(report) != fields:
        raise ValueError('invalid_report_fields')
    if (report['format'] != 'acve-consumer-conformance/0.1.0'
            or report['implementation'] != kind or type(report['passed']) is not bool):
        raise ValueError('invalid_report_metadata')
    source = root / ('acve/observation.py' if kind == 'personal' else 'observation.py')
    if report['implementation_sha256'] != digest(source):
        raise ValueError('implementation_binding_mismatch')
    raw = (corpus_path or root / CORPUS).read_bytes()
    if report['corpus_sha256'] != hashlib.sha256(raw).hexdigest():
        raise ValueError('corpus_binding_mismatch')
    corpus = strict_json(raw)
    if (type(corpus) is not dict or corpus.get('format') != 'acve-observation-conformance/0.1.0'
            or type(corpus.get('base')) is not dict
            or type(corpus.get('cases')) is not list or not 1 <= len(corpus['cases']) <= 2048):
        raise ValueError('invalid_corpus')
    cases = {}
    for case in corpus['cases']:
        if (type(case) is not dict or set(case) != {'id', 'changes', 'expression', 'at', 'expected'}
                or type(case['id']) is not str or not case['id'].strip() or case['id'] in cases
                or type(case['changes']) is not dict):
            raise ValueError('invalid_corpus_case')
        # Empty/partial oracles make all(... for expected.items()) vacuously
        # true. Require an explicit rejection or complete normalized outcome.
        expected = case['expected']
        if type(expected) is not dict:
            raise ValueError('invalid_corpus_oracle')
        if set(expected) == {'error'}:
            if expected['error'] is not True:
                raise ValueError('invalid_corpus_oracle')
        elif (set(expected) != {'result', 'reasons'}
                or expected['result'] not in ('true', 'false', 'unknown')
                or type(expected['reasons']) is not list
                or any(type(reason) is not str for reason in expected['reasons'])
                or expected['reasons'] != sorted(set(expected['reasons']))):
            raise ValueError('invalid_corpus_oracle')
        cases[case['id']] = case
    if type(report['cases']) is not list or len(report['cases']) != len(cases):
        raise ValueError('incomplete_report')
    seen = set()
    passed = []
    for row in report['cases']:
        if (type(row) is not dict or type(row.get('id')) is not str or row['id'] not in cases
                or row['id'] in seen or type(row.get('accepted')) is not bool
                or type(row.get('passed')) is not bool):
            raise ValueError('invalid_report_case')
        seen.add(row['id'])
        case = cases[row['id']]
        expected = case['expected']
        if row['accepted']:
            if set(row) != {'id', 'accepted', 'passed', 'outcome'} or type(row['outcome']) is not dict:
                raise ValueError('invalid_case_outcome')
            document = copy.deepcopy(corpus['base'])
            document.update(case['changes'])
            unsigned = {k: v for k, v in document.items() if k != 'integrity'}
            computed = hashlib.sha256(json.dumps(unsigned, sort_keys=True, ensure_ascii=True,
                separators=(',', ':'), allow_nan=False).encode('ascii')).hexdigest()
            subject = document['subject']
            binding = {'format': 'acve-observation-result/0.1.0',
                'observation_id': document['observation_id'], 'observation_sha256': computed,
                **{key: subject[key] for key in ('execution_id', 'session_id', 'configuration_epoch')}}
            outcome = row['outcome']
            if (set(outcome) != set(binding) | {'result', 'reasons'}
                    or any(type(outcome[key]) is not type(value) or outcome[key] != value
                           for key, value in binding.items())
                    or outcome['result'] not in ('true', 'false', 'unknown')
                    or type(outcome['reasons']) is not list
                    or any(type(reason) is not str for reason in outcome['reasons'])):
                raise ValueError('invalid_outcome_binding')
            actual = expected.get('error') is not True and all(outcome.get(key) == value for key, value in expected.items())
        else:
            if not {'id', 'accepted', 'passed'} <= set(row) <= {'id', 'accepted', 'passed', 'harness_error'}:
                raise ValueError('invalid_rejected_case')
            if 'harness_error' in row and (type(row['harness_error']) is not str
                    or not re.fullmatch('[A-Za-z_][A-Za-z0-9_]{0,127}', row['harness_error'])):
                raise ValueError('invalid_harness_error')
            actual = expected.get('error') is True and 'harness_error' not in row
        if row['passed'] is not actual:
            raise ValueError('case_pass_claim_mismatch')
        passed.append(actual)
    actual_pass = bool(passed) and all(passed)
    if report['passed'] is not actual_pass or returncode != (0 if actual_pass else 1):
        raise ValueError('aggregate_pass_claim_mismatch')


def consumer(root: Path, kind: str, corpus_path: Path | None = None) -> dict:
    selected_corpus = corpus_path or root / CORPUS
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(ROOT / "tools/observation_consumer.py"),
         "--root", str(root), "--kind", kind, "--corpus", str(selected_corpus)],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    if result.returncode not in (0, 1):
        raise ValueError(f"{kind} consumer unavailable or failed to load")
    report = strict_json(result.stdout)
    verify_report(report, root, kind, result.returncode, selected_corpus)
    return report


def check(personal_root: Path, enterprise_root: Path) -> dict:
    personal_root = personal_root.resolve(strict=True)
    enterprise_root = enterprise_root.resolve(strict=True)
    paths = [("schema", "schemas/observation.schema.json", "contracts/observation.schema.json"),
             ("corpus", CORPUS, CORPUS)]
    contracts = [{"name": name, "personal_sha256": digest(personal_root / left),
                  "enterprise_sha256": digest(enterprise_root / right)} for name, left, right in paths]
    for contract in contracts:
        contract["equal"] = contract["personal_sha256"] == contract["enterprise_sha256"]
    if not all(item["equal"] for item in contracts):
        return {"format": "acve-alignment/0.1.0", "passed": False, "contracts": contracts,
                "consumers": [], "differences": ["shared_contract_drift"]}
    left = consumer(personal_root, "personal")
    right = consumer(enterprise_root, "enterprise")
    left_cases = {row["id"]: row for row in left["cases"]}
    right_cases = {row["id"]: row for row in right["cases"]}
    differences = []
    for identity in sorted(left_cases.keys() | right_cases.keys()):
        if left_cases.get(identity) != right_cases.get(identity):
            differences.append(identity)
    return {"format": "acve-alignment/0.1.0",
            "passed": left["passed"] and right["passed"] and not differences,
            "contracts": contracts, "consumers": [left, right], "differences": differences}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--personal-root", type=Path, required=True)
    parser.add_argument("--enterprise-root", type=Path, default=ROOT)
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = check(args.personal_root, args.enterprise_root)
    except (OSError, ValueError, subprocess.SubprocessError):
        print(json.dumps({"format": "acve-alignment/0.1.0", "passed": False, "error": "input_or_consumer_error"}))
        return 2
    if args.summary:
        report["consumers"] = [{"implementation": row["implementation"],
                                "implementation_sha256": row["implementation_sha256"],
                                "cases": len(row["cases"]), "passed": row["passed"],
                                "failed": [case["id"] for case in row["cases"] if not case["passed"]]}
                               for row in report["consumers"]]
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
