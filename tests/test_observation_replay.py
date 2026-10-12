"""Replay integrity and session isolation, using synthetic evidence only."""
import copy
import json
from pathlib import Path
import unittest

from observation import seal_observation
from observation_replay import ReplayError, replay


BASE = json.loads((Path(__file__).resolve().parents[1] / 'conformance/observation-v0.1.0.json').read_text())['base']
AT = '2026-01-01T12:30:00Z'
QUERY = {'eq': {'path': '/model/name', 'value': 'model-a'}}


def event(identity='obs-a', session='session-a', epoch=0, model='model-a'):
    doc = copy.deepcopy(BASE)
    doc['observation_id'] = identity
    doc['subject'].update(session_id=session, execution_id='execution-' + identity, configuration_epoch=epoch)
    doc['assertions'][0]['value'] = model
    return seal_observation(doc)


class ReplayTests(unittest.TestCase):
    def test_empty_not_a_successful_replay(self):
        with self.assertRaises(ReplayError):
            replay([], QUERY, at=AT)

    def test_separate_receipts_not_overall_success(self):
        result = replay([event()], QUERY, at=AT)
        self.assertEqual(result['format'], 'acve-observation-replay/0.1.0')
        self.assertEqual(result['evaluations'][0]['result'], 'true')
        self.assertEqual(result['events'][0]['receipts']['durability'], 'failed')
        self.assertNotIn('success', result)
        self.assertNotIn('authorized', result)

    def test_identical_duplicate_id_is_idempotent(self):
        doc = event()
        result = replay([doc, copy.deepcopy(doc)], QUERY, at=AT)
        self.assertEqual(len(result['evaluations']), 1)
        self.assertEqual(result['duplicate_count'], 1)

    def test_conflicting_duplicate_rejected_before_any_evaluation(self):
        from unittest.mock import patch
        with patch('observation_replay.evaluate_observation') as evaluate:
            with self.assertRaisesRegex(ReplayError, 'observation_id_collision'):
                replay([event(), event(model='model-b')], QUERY, at=AT)
            evaluate.assert_not_called()

    def test_concurrent_sessions_have_independent_epochs(self):
        result = replay([event('a', epoch=3), event('b', session='session-b', epoch=0),
                         event('c', epoch=4, model='model-b')], QUERY, at=AT)
        self.assertEqual([r['result'] for r in result['evaluations']], ['true', 'true', 'false'])
        self.assertEqual(len(result['sessions']), 2)
        self.assertEqual(result['sessions'][0]['configuration_epochs'], [3, 4])

    def test_epoch_regression_is_rejected(self):
        with self.assertRaisesRegex(ReplayError, 'configuration_epoch_regression'):
            replay([event('a', epoch=2), event('b', epoch=1)], QUERY, at=AT)

    def test_same_session_id_on_other_host_not_conflated(self):
        second = event('b', epoch=0)
        second['subject']['host'] = 'other-host'
        second = seal_observation(second)
        result = replay([event('a', epoch=3), second], QUERY, at=AT)
        self.assertEqual(len(result['sessions']), 2)

    def test_tamper_and_unsealed_input_rejected(self):
        for change in ('tamper', 'unsealed'):
            doc = event()
            if change == 'tamper':
                doc['subject']['session_id'] = 'other'
            else:
                del doc['integrity']
            with self.subTest(change=change), self.assertRaises(ReplayError):
                replay([doc], QUERY, at=AT)

    def test_does_not_mutate_or_retain_mutable_input(self):
        doc = event()
        saved = copy.deepcopy(doc)
        result = replay([doc], QUERY, at=AT)
        self.assertEqual(doc, saved)
        result['events'][0]['receipts']['durability'] = 'succeeded'
        self.assertEqual(doc, saved)

    def test_invalid_query_rejected_even_with_good_evidence(self):
        with self.assertRaises(ReplayError):
            replay([event()], {'not': QUERY}, at=AT)

    def test_bounds_and_input_types(self):
        for docs in (None, {}, 'private-sentinel', [event()] * 1025):
            with self.subTest(kind=type(docs)), self.assertRaises(ReplayError) as caught:
                replay(docs, QUERY, at=AT)
            self.assertNotIn('private-sentinel', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
