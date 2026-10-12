"""Bounded offline replay of sealed observations; not an authorization engine.

Input order is explicit ingestion order, not a claim of chronological order.
Epochs may stay equal or increase within (agent, host, surface, session_id).
Identical ID/digest deliveries are idempotent; conflicting deliveries fail.
No references are fetched, and receipt states never imply overall success.
"""
from copy import deepcopy

from observation import ObservationError, evaluate_observation, validate_observation


class ReplayError(ValueError):
    """Value-free replay error."""


def replay(documents: list[dict], expression: dict, *, at: str) -> dict:
    """Validate the whole batch before evaluating, preserving session identity."""
    if type(documents) is not list or not 1 <= len(documents) <= 1024:
        raise ReplayError('invalid_batch_size_or_type')
    unique = []
    seen = {}
    sessions = {}
    duplicate_count = 0
    for document in documents:
        if validate_observation(document):
            raise ReplayError('invalid_observation')
        identity = document['observation_id']
        digest = document['integrity']['sha256']
        if identity in seen:
            if seen[identity] != digest:
                raise ReplayError('observation_id_collision')
            duplicate_count += 1
            continue
        seen[identity] = digest
        subject = document['subject']
        key = tuple(subject[name] for name in ('agent', 'host', 'surface', 'session_id'))
        epoch = subject['configuration_epoch']
        if key not in sessions:
            sessions[key] = {'agent': key[0], 'host': key[1], 'surface': key[2],
                             'session_id': key[3], 'configuration_epochs': []}
        epochs = sessions[key]['configuration_epochs']
        if epochs and epoch < epochs[-1]:
            raise ReplayError('configuration_epoch_regression')
        if not epochs or epoch != epochs[-1]:
            epochs.append(epoch)
        unique.append(document)
    try:
        evaluations = [evaluate_observation(doc, expression, at=at) for doc in unique]
    except ObservationError:
        raise ReplayError('invalid_evaluation_input') from None
    events = [{'observation_id': doc['observation_id'],
               'observation_sha256': doc['integrity']['sha256'],
               'subject': deepcopy(doc['subject']), 'source': deepcopy(doc['source']),
               'links': deepcopy(doc['links']), 'receipts': deepcopy(doc['receipts'])}
              for doc in unique]
    return {'format': 'acve-observation-replay/0.1.0', 'evaluated_at': at,
            'duplicate_count': duplicate_count, 'sessions': list(sessions.values()),
            'events': events, 'evaluations': evaluations}
