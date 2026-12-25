# hummbl-acve

> [!IMPORTANT]
> **Superseded by `hummbl-io/chitin` (internal repo — fleet members only).**
> Consolidated ACVE development, schemas, tools, and fleet vulnerability records have moved to `hummbl-io/chitin` (internal repo — fleet members only) under the `chitin` package namespace. This public repository is retained as a historical reference snapshot while open issues are triaged.

**ACVE — Agentic Configuration Vulnerability Enumeration.**

A CVE-style registry for **resolved AI agent configurations** — not components,
but the composed unit: harness + model + goal + tools + permissions + policy.

```
agent contract (package.json) -> agent-lock (package-lock.json) -> ACVE record (CVE entry)
     declares intent                 what actually resolved          "configs shaped like X
                                                                       are vulnerable to Y"
```

Zero dependencies. Python 3.11+ stdlib only. Everything here runs offline.

## Status

**Superseded historical scaffold — not the canonical source of truth.** This
repo was created 2026-09-25 as the staging home for ACVE consolidation. Active
consolidated development now lives in `hummbl-io/chitin` (internal repo — fleet
members only). The table below documents the pre-consolidation snapshot preserved
here for historical reference:

| Source | Holds | Missing |
|---|---|---|
| `hummbl-dev/acve` (private, Apache-2.0, pushed 2026-09-22) | `acve/` package (cli, feed, lockhash, match, validator), `tests/`, `pyproject.toml`, CI `validate.yml`, `SPEC.md` | all records after `ACVE-2026-00001` |
| `.agents/docs/schemas/acve/` (tracked in hummbl-io/agents) (internal repo — fleet members only) | records `ACVE-2026-00001`..`00013`+, `feed.jsonl`, `acve_lockgen.py`, `acve_fleet_sweep.py` | package structure, tests, CI, pyproject |

Do not treat this README as evidence that either source has been migrated.

### Reconciliation candidate — 2026-10-07

An offline, review-only reconciliation tool now checks pinned source records
without migrating them. See [the checkpoint](docs/RECONCILIATION-CHECKPOINT.md)
for source revisions, evidence, limitations, and the proposed cross-repository
responsibilities. The two registries assign `ACVE-2026-00001` to different
vulnerabilities; they must remain separate pending an explicit namespace decision.

Run the synthetic tests with `python -B -m unittest discover -s tests -v`.
`tools/reconcile_acve.py --help` describes the read-only source inspection CLI.
Its exit codes are 0 (review checks passed), 1 (review hold), and 2 (input error).
Even exit 0 is **not** migration approval or evidence that a deployment is safe.

### Draft composition profile

The review-only [composition import profile 0.1.0 draft](docs/COMPOSITION-PROFILE-0.1.0-DRAFT.md) provides a typed
AND/OR expression, source-qualified identity, lifecycle mapping, and a
lossless base64 envelope for each native record. `composition.py` validates the
envelope against the local schema and then rechecks the native schema, source
bytes, identity, lifecycle, and normalized expression before restoring a
record. It never opens the declared source path or evaluates live deployment
state.

Run the contract suite with `python -B -m unittest discover -s tests -v`.
For native-record import checks, use the [complete pinned-source command](docs/RECONCILIATION-CHECKPOINT.md#pinned-sources),
which supplies both repository roots, both commit references, and
`--check-composition`. It returns exit 1 while the known cross-source ID
collision remains a review hold. Its summary includes source metadata and check
results, never native record payloads. This draft is not a migration, live
affectedness matcher, or canonical namespace decision.

## Why this repo exists

### Aligned execution evidence candidate — 2026-10-12 (historical)

At the time of this 2026-10-12 milestone (prior to consolidation in
`hummbl-io/chitin` (internal repo — fleet members only)), the working direction
was to retain both standalone repositories and keep them aligned.
This candidate adds an independent enterprise observation evaluator, shared
schema/conformance fixtures, a cross-repository checker, and an offline synthetic
capability replay. See [the observation profile](docs/OBSERVATION.md) and
[implementation scope](docs/EXECUTION-EVIDENCE-BUILD.md). Native advisory formats
and source-qualified record identities remain unchanged. No production lifecycle
or personal check-in is executed by the replay.

```sh
python -B tools/check_alignment.py --personal-root ../acve --summary
python -B tools/replay_capability_demo.py --personal-root ../acve --fleet-root ../agents
```

Supply trusted local checkouts: these tools execute their local Python source.
An aligned test result is not authorization, an independent review, or a safety
verdict. This implementation does not choose a canonical advisory dialect.

Two divergent ACVE implementations were verified on 2026-09-25:

1. **Schema name drift** — upstream uses `schemas/agent-vulnerability.schema.json`;
   the `.agents` copy uses `acve-record.schema.json`. Record portability between
   the two is **verified as NOT portable** - all 13 records fail the upstream schema
   identically, and the conflict is a data model, not a format. See
   `docs/ACVE-CONSOLIDATION.md`.
2. **Record drift** — upstream carries 1 record; `.agents` carries 13+, and those
   records name live fleet agents (`devin`, `grok-build`, `opencode`, `pi`).
   The registry with the real content is the one with the weaker engineering.
3. **Operational claim corrected** — the original assertion that
   `\HUMMBL\ACVE-FleetSweep` was broken because of an empty working directory
   was subsequently retracted on the canonical bus. A findings exit code must
   not be equated with a crash. See the checkpoint's evidence references. This
   reconciliation does not assess current task health or change the sweep.

## Visibility decision

Private, deliberately. ACVE records enumerate weaknesses in HUMMBL's own agent
configurations and name the agents they affect. Under the staged-delivery rule in
`claude-code-guardrails`/`claim-honesty-protocol` §12, that is adversarially
actionable material: private first, sanitize before any public registry.

A public ACVE registry is a reasonable long-term goal — the format is more useful
the more people use it — but publishing our own affected configs is a separate
decision from publishing the schema.

## Open questions (historical — pre-consolidation)

> **Historical note:** The questions below reflect the 2026-10-12
> pre-consolidation state before active ACVE development moved to
> `hummbl-io/chitin` (internal repo — fleet members only).

1. Which schema is canonical, `agent-vulnerability.schema.json` or `acve-record.schema.json`?
2. Prior to consolidation in `hummbl-io/chitin` (internal repo — fleet members only), both `hummbl-dev/acve` and `hummbl-io/hummbl-acve` were kept aligned. Publication and archival disposition are now tracked separately while open issues are triaged.
3. Does the fleet sweep eventually move here, or remain in `.agents`? No task repair is implied by this repository decision.
4. Should the schema be published separately from the records?

## License

Apache-2.0. See [LICENSE](LICENSE).
