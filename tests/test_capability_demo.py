"""The demo links reference-only context, not personal records or authority."""
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
import io
import json
from tools import replay_capability_demo as demo

from tools.replay_capability_demo import build_documents, QUERY, AT
from observation import evaluate_observation
from observation_replay import replay


def projection(receipt, **fields):
    return {'format': 'acve-observation/0.1.0', **fields,
            'assertions': [{'path': '/execution/invocation', 'status': 'known', 'basis': 'observed',
                            'value': receipt['invocation'], 'evidence_ref': 'synthetic:receipt'}],
            'receipts': {'invocation': receipt['invocation'], 'transport': 'unknown',
                         'durability': 'failed' if receipt['native_result'].get('local_durability') else 'unknown',
                         'evaluation': 'not_attempted'}}


class DemoTests(unittest.TestCase):
    def test_cli_error_is_structured_and_redacted(self):
        output = io.StringIO()
        with patch.object(demo, 'run', side_effect=ValueError('private-sentinel')), redirect_stdout(output):
            code = demo.main(['--personal-root', 'personal', '--fleet-root', 'fleet'])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(output.getvalue())['error'], 'input_or_consumer_error')
        self.assertNotIn('private-sentinel', output.getvalue())

    def test_cli_distinguishes_pass_from_hold(self):
        for passed in (True, False):
            output = io.StringIO()
            with patch.object(demo, 'run', return_value={'passed': passed}), redirect_stdout(output):
                code = demo.main(['--personal-root', 'personal', '--fleet-root', 'fleet'])
            self.assertEqual(code, 0 if passed else 1)
            self.assertEqual(json.loads(output.getvalue()), {'passed': passed})

    def test_expected_true_false_unknown_transitions(self):
        docs, expected = build_documents(projection)
        results = [evaluate_observation(doc, QUERY, at=AT)['result'] for doc in docs]
        self.assertEqual(results, expected)
        self.assertEqual(results, ['true', 'true', 'true', 'false', 'unknown', 'unknown'])

    def test_reference_links_do_not_grant_authority(self):
        docs, _ = build_documents(projection)
        relations = {item['rel'] for item in docs[0]['links']}
        self.assertTrue({'objective', 'authorization', 'capacity', 'capability', 'taxonomy',
                         'base120', 'factory-admission', 'policy', 'evaluation'} <= relations)
        self.assertNotIn('authorized', docs[0])
        self.assertNotIn('cogstate', docs[0])

    def test_replay_duplicate_and_concurrent_session(self):
        docs, _ = build_documents(projection)
        result = replay(docs + [docs[0]], QUERY, at=AT)
        self.assertEqual(result['duplicate_count'], 1)
        self.assertEqual(len(result['sessions']), 2)
        self.assertEqual(result['events'][1]['receipts']['durability'], 'failed')
        self.assertEqual(result['evaluations'][1]['result'], 'true')


if __name__ == '__main__':
    unittest.main()
