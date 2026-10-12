# Execution evidence integration build

Status: implementation candidate, 2026-10-12. Both ACVE repositories remain active. This work adds an offline shared interface; it does not reassign native advisory namespaces, merge the two existing dialects, or change frozen native formats.

## Deliverables

1. A versioned observation contract, a synthetic conformance corpus, and independently implemented consumers in personal and enterprise ACVE.
2. An offline cross-repository checker that fails on contract/corpus drift or differing expected outcomes.
3. A fleet capability manifest and resolver for start-session/end-session with explicit entrypoint, cwd, inputs, effects and result semantics. Resolution is read-only; execution is a separate explicit operation.
4. Adapters producing source-qualified, session-scoped observations and preserving observed/configured/inferred/unknown distinctions.
5. Synthetic replay linking an authorized objective/capacity projection, taxonomy/Base120/factory references, execution/configuration transitions, separate receipts and independently evaluated outcomes.
6. Targeted regression/adversarial tests, packaging checks, documentation and review artifacts. A passing structural replay is not an RSI admission or proof of deployment safety.

## Observation v0.1.0 candidate

Root keys (closed): format, observation_id, observed_at, valid_until, subject, source, assertions, links, receipts, integrity.

- format: `acve-observation/0.1.0`.
- observation_id: nonempty identifier, independently assigned; replay must reject one ID with different content.
- observed_at, valid_until: RFC3339 timestamps with timezone; require observed_at < valid_until. Caller supplies evaluation time explicitly.
- subject (closed): agent, host, surface, session_id, execution_id (all nonempty strings), configuration_epoch (nonnegative integer, booleans excluded). These are reported identities, not authentication.
- source (closed): repository (owner/name or explicit namespace), revision (40 lowercase hex commit), path (repository-relative POSIX path). The consumer never dereferences source paths or URLs.
- assertions: array of unique exact JSON Pointer paths. Each closed entry has path, status, basis, evidence_ref; value is present iff status=known. Status: known/unknown/invalid/unavailable. Basis: observed/configured/inferred. evidence_ref is a nonempty source reference, not fetched. JSON null is a valid known value and differs from missing evidence. Paths must be canonical escaped JSON Pointers; no selectors/wildcards. Consumer claims require observed evidence; configured/inferred evidence yields unknown even if value agrees.
- links: array of closed objects {rel, namespace, id, revision}. rel: objective, authorization, capacity, capability, taxonomy, base120, factory-admission, policy, evaluation. Values are nonempty references, never personal narrative. Links do not themselves authorize anything.
- receipts (closed): invocation, transport, durability, evaluation; each required and one of succeeded/failed/unknown/not_attempted. No aggregate success field.
- integrity (closed): algorithm=`acve-observation-json/0.1.0`, sha256 (64 lowercase hex). Digest covers the complete document except integrity; changing observation time changes observation identity. It does not replace native config_sha256 or authenticate provenance.

Canonical bytes: Python-compatible JSON sorted by Unicode scalar key order, ensure_ascii=True, separators=(',',':'), allow_nan=False, encoded ASCII; values limited to null, booleans, strings without lone surrogates, signed safe integers [-9007199254740991,9007199254740991], arrays and string-keyed objects. Floats and duplicate JSON keys are rejected; no silent numeric conversion. This is a named restricted canonical profile, not RFC8785/JCS. Maximum serialized input 1 MiB, nesting 32, total nodes 10000, assertions 512, expression nodes 1024 and depth 16.

## Query v0.1.0 candidate

Boundary clarifications from independent-consumer conformance: nonempty identifiers
must contain at least one non-whitespace character. A source repository is either
`owner/name` (each component uses ASCII letters, digits, underscore, dot or dash)
or `scheme:value` (scheme starts with an ASCII letter; remaining scheme characters
are letters, digits, plus, dot or dash; value is nonempty and whitespace-free).
Sealing an existing document requires correctly shaped integrity metadata with
the supported algorithm and a lowercase 64-hex digest; only that digest is
recomputed. Invalid metadata is not silently repaired. Leap seconds are outside
this timestamp profile. Nesting counts containers (root = 1); node counts include
values and containers, not object keys.

Evaluation expression nodes are exactly one of:

- {"all": [nodes...]} or {"any": [nodes...]} (nonempty)
- {"eq": {"path": "/model/name", "value": "synthetic-model"}}
- {"exists": {"path": "/tools/0/enabled", "value": true}}

No dynamic evaluation, regex, URL access or shell. Missing assertions and non-observed/non-known evidence yield unknown. exists concerns positively observed existence; a known null still exists. The absence of a path in an incomplete observation is unknown, including exists=false. Type-aware equality: boolean true is not integer 1. Implement Kleene conjunction/disjunction: false dominates all, true dominates any, otherwise unknown propagates. Freshness failure (before observed_at or at/after valid_until) makes every leaf unknown, retaining reasons. Invalid envelope, unknown fields/operators, duplicate paths or hash mismatch raises a structured error, never false/no-hit.

Normalized result: {"format":"acve-observation-result/0.1.0", "observation_id":..., "observation_sha256":..., "execution_id":..., "session_id":..., "configuration_epoch":..., "result":"true|false|unknown", "reasons":[sorted unique reason codes]}.

Reason codes: missing_evidence, non_observed_evidence, unknown_evidence, invalid_evidence, unavailable_evidence, not_yet_valid, expired. Reasons include encountered leaves even if a Boolean operand determines the overall value; do not short-circuit away evidence limitations.

## Public API shared by independent implementations

`load_observation(raw: bytes) -> dict` performs bounded strict parsing and validation including digest.
`seal_observation(document: dict) -> dict` returns a deep copied validated document with computed integrity; no mutation of input.
`evaluate_observation(document: dict, expression: dict, *, at: str) -> dict` validates every call, never trusts an earlier validation of mutable JSON.
`validate_observation(document: dict) -> list[str]` returns bounded path/reason errors, does not print values or execute paths.
Use module-specific `ObservationError(ValueError)` for other APIs.

Personal implementation: acve/observation.py. Enterprise independent implementation: observation.py. The implementations may share the versioned JSON schema and conformance fixture bytes; they must not import or copy each other's validation/evaluation code.

## Conformance and real integration

Conformance vectors will cover each evidence status/basis, missing vs null, timestamp offsets/freshness boundaries, mixed Boolean expressions, integer/boolean equality, malformed/extra fields, duplicate keys and pointers, resource bounds, hash tampering, same observation ID with changed content and concurrent sessions/TierShift. Do not use native matchers as the oracle for their known defects.

Capability resolution and invocation receipts stay separate from ACVE advisory results. Initial native advisory adapters must report unsupported semantics explicitly; no silent translation of conjunction/disjunction or unknown fields. Keep human narratives in their designated stores; synthetic examples use reference-only operational projections. Existing session registry remains the live coordination source, not a new authority invented by the evidence layer.
