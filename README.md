# hummbl-acve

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

**Scaffold — not yet the canonical source of truth.** This repo was created
2026-09-25 as the org home for ACVE. The consolidation described in
`docs/ACVE-CONSOLIDATION.md` has **not** been executed. Until it is, the two
pre-existing sources remain authoritative for their own contents:

| Source | Holds | Missing |
|---|---|---|
| `hummbl-dev/acve` (private, Apache-2.0, pushed 2026-09-22) | `acve/` package (cli, feed, lockhash, match, validator), `tests/`, `pyproject.toml`, CI `validate.yml`, `SPEC.md` | all records after `ACVE-2026-00001` |
| `.agents/docs/schemas/acve/` (tracked in hummbl-io/agents) | records `ACVE-2026-00001`..`00013`+, `feed.jsonl`, `acve_lockgen.py`, `acve_fleet_sweep.py` | package structure, tests, CI, pyproject |

Do not treat this README as evidence that either source has been migrated.

## Why this repo exists

Two divergent ACVE implementations were verified on 2026-09-25:

1. **Schema name drift** — upstream uses `schemas/agent-vulnerability.schema.json`;
   the `.agents` copy uses `acve-record.schema.json`. Record portability between
   the two is **verified as NOT portable** - all 13 records fail the upstream schema
   identically, and the conflict is a data model, not a format. See
   `docs/ACVE-CONSOLIDATION.md`.
2. **Record drift** — upstream carries 1 record; `.agents` carries 13+, and those
   records name live fleet agents (`devin`, `grok-build`, `opencode`, `pi`).
   The registry with the real content is the one with the weaker engineering.
3. **Operational drift** — the daily `\HUMMBL\ACVE-FleetSweep` scheduled task runs
   `.agents/docs/schemas/acve/acve_fleet_sweep.py` and has been **failing**
   (`LastTaskResult=1`, last run 2026-09-25T06:00 local). Reproduced: the script
   exits 0 when run from `.agents` and exits 1 from any other working directory,
   and the task definition has an **empty `WorkingDirectory`**. The sweep is a
   fleet security control that has not produced a result on its schedule.

## Visibility decision

Private, deliberately. ACVE records enumerate weaknesses in HUMMBL's own agent
configurations and name the agents they affect. Under the staged-delivery rule in
`claude-code-guardrails`/`claim-honesty-protocol` §12, that is adversarially
actionable material: private first, sanitize before any public registry.

A public ACVE registry is a reasonable long-term goal — the format is more useful
the more people use it — but publishing our own affected configs is a separate
decision from publishing the schema.

## Open questions (routed for fleet consensus)

1. Which schema is canonical, `agent-vulnerability.schema.json` or `acve-record.schema.json`?
2. Does `hummbl-dev/acve` (personal account) get archived and redirected here, or stay as the public-facing format repo with this repo holding fleet records?
3. Does the fleet sweep move here and run from this repo, or stay in `.agents` with a fixed `WorkingDirectory`?
4. Should the schema be published separately from the records?

## License

Apache-2.0, inherited from `hummbl-dev/acve`. To be added with the code migration.
