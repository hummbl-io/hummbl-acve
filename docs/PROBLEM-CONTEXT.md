# Offline problem-context adapter (candidate)

One reference-only bridge from the existing Millennium/wicked crosswalk to ACVE
observations. It does not merge the personal and enterprise repositories or
change either observation contract. It is a separate candidate stacked on the
enterprise observation implementation at `11fb5e091299a81af095a072aa75df697c9ae479`.
No dataset publication, live capability invocation, authorization, or proof claim.

## Inputs and pins

`adapt_context(crosswalk_bytes, pin=..., expected_pin=..., millennium=...,
wicked=..., claim="context")` requires a complete local 98-pair JSONL snapshot.
Both pins have exactly `namespace`, `revision`, `path`, `sha256`. Revision is a
40-character lowercase commit ID; SHA-256 binds the exact file bytes. Actual and
expected metadata must match, and the bytes must match the expected digest.
Supply expected pins from a separately trusted selection, not from untrusted
input. Hashes detect drift; they do not authenticate authors or source truth.
An old deliberately pinned research snapshot is allowed. “Stale” means a mismatch
with the selected revision, not that historical research has expired by wall clock.

The checked-in [crosswalk pin](../contracts/problem-context-crosswalk.pin.json)
selects `hummbl-io/agents` commit `9c18d4212351fc764d846484bc9056cf31acd6b5`,
`docs/research/millennium-wicked-crosswalk/dataset/pairs.jsonl`.
Its 66,882 exact Git blob bytes hash to
`72e01b4d729681be600b78ee69173f1e069aac1389f793d5073af3b6bc182cc5`.
This is the existing comparison table, not a copy or replacement dataset.
Line-ending changes alter the file digest and are rejected against this pin.

Problem references have exactly `namespace`, `revision`, `id`:

| Namespace | Revision | IDs |
|---|---|---|
| `hummbl:millennium-sourced/1` | `2c6b3081a9be43d64d8bce30f1a826d80886de50` | M1–M7 |
| `hummbl:millennium-council/1` | `af6015697a1f2e21e55a23c07d01e2952593eaa4` | M1–M7 |
| `hummbl:wicked-crosswalk/1` | `2c6b3081a9be43d64d8bce30f1a826d80886de50` | P1–P14 |

These are adapter-qualified names for the existing numbered lists, not a new
universal taxonomy. The map is pinned to the existing `dataset/build_dataset.py`
at the comparison revision above:

| Council | M1 | M2 | M3 | M4 | M5 | M6 | M7 |
|---|---|---|---|---|---|---|---|
| Sourced | M7 | M1 | M2 | M4 | M3 | M5 | M6 |

A bare `M1`, unsupported revision, duplicate pair, incomplete grid, contradictory
category, or inconsistent council tally fails closed. Sourced M7 refers to the
historic Poincaré problem family; its presence is not an “unsolved” assertion.

## Meaning of output

The versioned `acve-problem-context/0.1.0` object contains only references,
enumerated summaries, and an optional reported event timestamp. No names,
quotes, kernels, model rationales, event text, source ledger names, goal IDs,
validation claims, citation counts, or HRSI/HULE prose are copied from rows.
Caller-supplied pin metadata is trusted reference input, not automatically private
data redaction. Do not put narratives or secrets into pin fields.

- S1/S2/S3 become **reported** analogy/shared mathematics/dependency grades.
- Council-only admission becomes **reported model agreement about an analogy**.
- Neither/rejected pairs remain `unknown`, not proof that no relationship exists.
- `claim=analogy|shared_mathematics|dependency` checks whether the record's grade
  supports that level; success says `supported_by_record_not_verified`.
- Unsupported claims fail, including dependency from S2 or a council-only row.
  Proof, formally checked proof, verified, and validated claims are never admitted.
- `proof_status` and `runtime_status` remain `not_assessed`.

Even S3 is an imported judgment, not independent citation validation. The adapter
does not fetch cited URLs, adjudicate a theorem, or infer that solving a Millennium
problem solves a wicked problem. It validates the consumed structural fields, not
the truth or complete native schema of every unused annotation.

Each row reference carries file metadata/digest, a one-based physical `jsonl:N`
locator, and a row-byte SHA-256 excluding its LF/CRLF terminator. Blank rows are
rejected. The context digest uses sorted-key ASCII JSON with compact separators;
it detects accidental mutation, not malicious replacement by a party able to
rewrite both content and digest.

## Optional Wicked Problems event

Provide all four: `event_blob`, `event_pin`, `expected_event_pin`, `event_line`.
The full supplied snapshot is checked for duplicate `(source, line)` keys before
selecting the physical JSONL line. Uniqueness is proven only within those pinned
bytes, not across revisions or other corpora. `source` and `line` are used for
validation but not emitted. Timestamp remains historical, with `unknown` for
missing/null. Invalid non-null timestamps are rejected, not silently refreshed.

The existing dataset is `hummbl-hf/agent-wicked-problems-40k`, examined via its
[pinned card](https://huggingface.co/datasets/hummbl-hf/agent-wicked-problems-40k/blob/561c4dd82d6ccaa36b2443255da47a9bc543f931/README.md).
For a local event snapshot, use `namespace=hf:hummbl-hf/agent-wicked-problems-40k`,
that revision, `path=wicked_problems_40k.jsonl`, and an independently selected
file digest. This build has **not** downloaded or qualified the complete event
corpus and does not ship an invented digest for it. Event tests are synthetic.

The card does not establish equivalence between its event taxonomy and the
crosswalk's fourteen labels. Therefore event association is explicitly
`caller_selected_not_verified`; matching `P1` spellings never create a join.
A source-reviewed taxonomy bridge would be a separate follow-up. Reported
`validation_status` and `sources_count` never upgrade evidence.

## CLI

Supply a local exact-byte export of the pinned comparison table:

```sh
python tools/problem_context.py --crosswalk /local/pairs.jsonl --pin contracts/problem-context-crosswalk.pin.json --millennium-id M1 --millennium-namespace hummbl:millennium-sourced/1 --millennium-revision 2c6b3081a9be43d64d8bce30f1a826d80886de50 --wicked-id P1 --wicked-namespace hummbl:wicked-crosswalk/1 --wicked-revision 2c6b3081a9be43d64d8bce30f1a826d80886de50 --claim shared_mathematics
```

Optional event flags: `--events /local/events.jsonl --event-pin /local/pin.json
--event-line 1`. Success emits context JSON and exits 0. Invalid, unsupported or
unavailable input emits a fixed redacted JSON error and exits 2. An unknown
relationship is valid context, not a claim that the problem was solved. CLI
argument syntax errors use argparse's normal stderr/exit-2 behavior.

Core code has no file, network, subprocess, credential, bus, or dataset-write
operations. The CLI reads only explicitly provided local paths and writes JSON
to stdout. Use trusted regular local files: byte bounds do not provide an OS
sandbox or timeout for devices/network shares. Blob bound: 32 MiB; row: 1 MiB;
100,000 physical rows; JSON depth 32; 10,000 values/keys per row. These are resource
limits, not a claim of streamed/constant-memory ingestion.

## ACVE projection

`observe_context(context, observation_id=..., observed_at=..., valid_until=...,
subject=..., source=...)` accepts an adapter-produced context and the existing
observation envelope fields. The context digest is rechecked. Times describe
the **local inspection**, not the event's time or current validity. The
relationship assertion is `basis=inferred`; proof/runtime assertions are unknown.
Both independent ACVE consumers consequently evaluate relationship truth as
`unknown`, even when the record-support check passed.

Invocation success means only this local projection completed. Transport,
durability, and evaluation receipts remain `not_attempted`. Persisting output or
running a scientific evaluation needs its own evidence. No new observation schema,
global registry, workflow activation, or permission is implied.

## Validation and remaining release gate

Tests: `python -m unittest discover -s tests -p 'test_problem_context*.py' -v`.
Full regression: `python -m unittest discover -s tests -v`.
Coverage: `python -m pytest tests/test_problem_context.py tests/test_problem_context_cli.py --cov=problem_context --cov=tools.problem_context --cov-report=term-missing`.
Type check: `python -m mypy --explicit-package-bases --follow-imports=skip problem_context.py tools/problem_context.py`.

Local validation on Windows/Python 3.14.6: 30 new tests; full suite 165 passed
(plus 177 pytest subtests). Coverage: adapter 100%, CLI 95%, combined 99%; the
two uncovered CLI lines are script-entry guards exercised separately by an
isolated subprocess test. Mypy passed for both new source files with imported
modules skipped. Bandit reported no findings; Gitleaks found no leaks. Semgrep
was unavailable and Arbiter was absent from the active Python environment;
neither is claimed passed. Stdlib/local imports only. Deslop review found no
additional abstraction to remove; no cleanup changes or deferrals were needed.

The real pinned table was validated locally in full; three selected outputs
(sourced M1/P1, council-only M2/P4, both M1/P6) produced identical bound `unknown`
relationship results through the personal and enterprise observation consumers.
No claim of full HF corpus validation follows. Independent review and the base
observation candidate's release gates remain outstanding; this is not deployment
or publication approval.

Pre-mortem: wrong-number joins (P1) are guarded by namespace/revision checks and
all-seven translation tests; inference-to-proof promotion (P1) by claim rejection
and unknown ACVE projections; event-data leakage/freshening (P1) by allowlisted
output and synthetic sentinel/history tests. Caller-supplied dishonest pins and
blocking special files remain trusted-local limitations, not solved by hashing.
No speculative plugin/provider framework or external runtime dependency added.
