"""Offline synthetic replay across two trusted ACVE roots and a fleet adapter.

The supplied roots are executable local source code, not untrusted data. No real
session lifecycle, bus, repository factory, personal check-in or service runs.
Passing demonstrates tested interoperability only, not RSI admission or safety.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from observation import seal_observation
from observation_replay import replay
from tools.check_alignment import consumer

AT = '2026-01-01T12:30:00Z'
QUERY = {'all': [{'eq': {'path': '/runtime/model', 'value': 'model-a'}},
                 {'eq': {'path': '/execution/invocation', 'value': 'succeeded'}}]}


def build_documents(projector):
    """Produce only synthetic records; no filesystem or personal-state reads."""
    documents = []
    transitions = [
        ('start', 'session.start', 'session-a', 0, 'model-a', 'observed', False),
        ('close-partial', 'session.end', 'session-a', 0, 'model-a', 'observed', False),
        ('parallel', 'session.start', 'session-b', 0, 'model-a', 'observed', False),
        ('tiershift', 'session.start', 'session-a', 1, 'model-b', 'observed', False),
        ('configured-only', 'session.start', 'session-a', 2, 'model-a', 'configured', False),
        ('expired', 'session.start', 'session-b', 0, 'model-a', 'observed', True),
    ]
    for identity, capability, session, epoch, model, basis, expired in transitions:
        native = ({'ok': True, 'stage': 'complete', 'local_durability':
                   {'ok': True, 'ledger_verified': False, 'ledger_error': 'synthetic-unwritten'}}
                  if capability == 'session.end' else {'bus_post_failed': False,
                    'invoke_post_ok': True, 'session_start_post_ok': True,
                    'session_registry': {'available': True}})
        receipt = {'format': 'capability-invocation/0.1.0', 'capability_id': capability,
                   'entrypoint_sha256': 'a' * 64, 'manifest_sha256': 'b' * 64,
                   'invocation': 'succeeded', 'returncode': 0, 'reason': 'exit_zero',
                   'native_result_status': 'parsed', 'native_result': native,
                   'transport': 'unknown', 'durability': 'unknown', 'evaluation': 'not_attempted'}
        links = [{'rel': rel, 'namespace': 'example/' + rel, 'id': identity_ref, 'revision': 'synthetic-v1'}
                 for rel, identity_ref in [('objective', 'replay-only'), ('authorization', 'synthetic-scope'),
                    ('capacity', 'synthetic-capacity-projection'), ('capability', capability),
                    ('taxonomy', 'synthetic-taxonomy'), ('base120', 'DE3'),
                    ('factory-admission', 'synthetic-packet'), ('policy', 'synthetic-boundary'),
                    ('evaluation', 'synthetic-oracle')]]
        document = projector(receipt, observation_id='synthetic-' + identity,
            subject={'agent': 'example-agent', 'host': 'example-host', 'surface': 'example-surface',
                     'session_id': session, 'execution_id': 'execution-' + identity, 'configuration_epoch': epoch},
            source={'repository': 'example/capability-fixture', 'revision': 'a' * 40,
                    'path': 'fixtures/' + identity + '.json'},
            observed_at='2026-01-01T12:00:00Z',
            valid_until='2026-01-01T12:30:00Z' if expired else '2026-01-01T13:00:00Z', links=links)
        document['assertions'].append({'path': '/runtime/model', 'status': 'known', 'basis': basis,
                                      'value': model, 'evidence_ref': 'synthetic:runtime-fixture'})
        documents.append(seal_observation(document))
    return documents, ['true', 'true', 'true', 'false', 'unknown', 'unknown']


def run(personal_root, fleet_root):
    adapter_path = (Path(fleet_root).resolve(strict=True) / 'scripts/capability_observation.py')
    spec = importlib.util.spec_from_file_location('fleet_capability_demo_adapter', adapter_path)
    if spec is None or spec.loader is None:
        raise ValueError('adapter_unavailable')
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    documents, expected = build_documents(adapter.project_invocation)
    replay_result = replay(documents + [deepcopy(documents[0])], QUERY, at=AT)
    corpus = {'format': 'acve-observation-conformance/0.1.0', 'base': documents[0], 'cases': []}
    expected_reasons = [[], [], [], [], ['non_observed_evidence'], ['expired']]
    for document, wanted, reasons in zip(documents, expected, expected_reasons):
        corpus['cases'].append({'id': document['observation_id'], 'changes': document,
            'expression': QUERY, 'at': AT, 'expected': {'result': wanted, 'reasons': reasons}})
    reports = []
    with tempfile.TemporaryDirectory(prefix='acve-synthetic-replay-') as temporary:
        fixture = Path(temporary) / 'corpus.json'
        fixture.write_text(json.dumps(corpus, ensure_ascii=True), encoding='utf-8')
        for root, kind in ((Path(personal_root).resolve(strict=True), 'personal'), (ROOT, 'enterprise')):
            reports.append(consumer(root, kind, fixture))
    same = reports[0]['cases'] == reports[1]['cases']
    return {'format': 'acve-capability-demo/0.1.0',
            'passed': same and all(report['passed'] for report in reports)
                and all(row['result'] == wanted and row['reasons'] == reasons
                        for row, wanted, reasons in zip(replay_result['evaluations'], expected, expected_reasons)),
            'synthetic_only': True, 'independent_review': 'not_implied',
            'rsi_admission': 'not_assessed', 'native_lifecycle_invoked': False,
            'adapter_sha256': hashlib.sha256(adapter_path.read_bytes()).hexdigest(),
            'consumers': [{'implementation': report['implementation'],
                           'implementation_sha256': report['implementation_sha256'],
                           'passed': report['passed'], 'cases': len(report['cases'])} for report in reports],
            'replay': replay_result}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--personal-root', required=True, type=Path)
    parser.add_argument('--fleet-root', required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        report = run(args.personal_root, args.fleet_root)
    except (OSError, ValueError, subprocess.SubprocessError):
        print(json.dumps({'format': 'acve-capability-demo/0.1.0', 'passed': False, 'error': 'input_or_consumer_error'}))
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
