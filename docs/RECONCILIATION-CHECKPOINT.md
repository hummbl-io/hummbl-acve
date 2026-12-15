# ACVE reconciliation checkpoint

Date: 2026-10-07. Status: **candidate for operator review, not adopted**.
Scope: the first checkpoint of a cross-repository safety-standards program.
No source records, source schemas, operational sweeps, or schedulers were changed.
No public release, canonical namespace assignment, or repository migration occurred.

Follow-up: after operator `continue`, the
[composition import draft](COMPOSITION-PROFILE-0.1.0-DRAFT.md) implements the next
checkpoint. The "Result and evidence" table remains the original 30-test snapshot;
the "Draft composition stage" section reports the subsequent 61-test suite.

## Result and evidence

The review tool preserves source-qualified identities and original record bytes,
checks each record against its own schema, and compares a candidate Boolean
expression with a separately written oracle over the original clauses.

| Check | Observed result | Meaning and limit |
|---|---|---|
| Synthetic unit/contract tests | 30 passed | Includes deliberate AND-to-OR, dropped-constraint, and misplaced-window mutations |
| Native schema checks | 14/14 passed | 1 upstream record and 13 fleet records; no cross-dialect portability claim |
| Independent schema implementation | 14/14 passed with installed `jsonschema` 4.25.1 | Draft 2020-12; schema self-validation passed; formats remain annotation-only |
| Boolean structure checks | 14 passed, 4,520 assignments | Exhaustive over the chosen opaque atoms, not over real configurations |
| Cross-source ID collisions | 1 | `ACVE-2026-00001`; both source records retained separately |
| CLI review disposition | Exit 1, hold | Expected collision gate, not permission to cut over |
| Independent non-author review | Pending | Tests and the independent validator are not non-author design review |

The machine-readable [evidence manifest](reconciliation-evidence.json) contains
source revisions, paths, byte hashes, counts, and review holds. It deliberately
omits record payloads and affected fleet configurations. It remains a private
review artifact, not an approved public vulnerability feed.

## Draft composition stage (2026-10-07)

The candidate now includes the review-only
[composition import profile 0.1.0 draft](COMPOSITION-PROFILE-0.1.0-DRAFT.md). It makes the Boolean structure
explicit (`all`/`any`), qualifies identity by source namespace, maps lifecycle
without inventing missing status, and preserves the exact native record bytes
inside a checksum-bound base64 envelope. Import and restore are deterministic
and never open the declared source path.

The contract suite has 61 passing tests, including deliberate AND-to-OR,
dropped-constraint, identity, lifecycle, checksum, base64, resource-bound,
and path-safety mutations. The pinned-source CLI with
`--check-composition` restores all 14 records exactly and returns exit 1 for
the known cross-source `ACVE-2026-00001` collision. This is a review hold, not
an authorization to migrate or publish. Independent non-author design review
and an explicit namespace decision remain pending.

## Pinned sources

| Source | Commit | Dialect |
|---|---|---|
| `hummbl-dev/acve` | `45885efb52c4e14961e265f757c70013c2eaf38d` | `avr/1.0.0` |
| `hummbl-io/agents` (internal repo — fleet members only), `docs/schemas/acve` | `9678f09a18020aed16ef47009b141a97b98445e4` | `1.0.0` |

The candidate checkout starts at `hummbl-io/hummbl-acve` commit
`c37d148c18ceaf746692992ab75d2d44bbaf9350`, on branch
`feat/codex/acve-reconcile-20261007`. It is an isolated clone, not a migration
of either source repository.

At this inspection, upstream `main` matched its pin. The local fleet pin was
not `main`, but its complete ACVE subtree Git object
`450ab4539df0aeae4e2747a74c66927141fa929e` matched the subtree obtained through
the GitHub Git Trees API for `agents/main` commit
`3a6c74e617ee8ac858b4c3679fb1f4b90efd7596`. This is a content comparison at
those revisions, not an assertion that future `main` is unchanged.

Reproduce both reconciliation and composition-import checks locally in PowerShell
from this repository root, with the existing source clones:

```powershell
python -B -m unittest discover -s tests -v
python -B tools/reconcile_acve.py `
  --upstream-root C:/Users/Owner/PROJECTS/acve `
  --upstream-ref 45885efb52c4e14961e265f757c70013c2eaf38d `
  --fleet-root C:/Users/Owner/.agents `
  --fleet-ref 9678f09a18020aed16ef47009b141a97b98445e4 `
  --check-composition
```

Expect exit 1 for the known cross-source ID review hold, with all 14 import
round-trips passing. Omit `--check-composition` to reproduce the original
`reconciliation-evidence.json` report without the additional import results.

The CLI reads immutable Git objects, not dirty working-tree files. It does not
fetch, execute source modules, write source files, run probes, or change tasks.
Python and Git are required; the tool and its tests use only the Python stdlib.
The separate `jsonschema` diagnostic used an already installed package; it is
not a new runtime dependency. Source labels identify configured input roles,
not cryptographically authenticated repository origins.

## Decisions requiring review

1. **Keep colliding IDs source-qualified during transition.** The upstream
   `00001` concerns unpinned MCP tool-description mutation; the fleet `00001`
   concerns automatic local tool loading from an untrusted working directory.
   These are not aliases of one vulnerability. Preserve
   `hummbl-dev/acve::ACVE-2026-00001` and
   `hummbl-io/agents (internal repo — fleet members only):docs/schemas/acve::ACVE-2026-00001` until an explicit
   registry/namespace policy assigns any future identifiers. Never overwrite
   either entry or infer equivalence from the shared number.
2. **Preserve composition before choosing a unified grammar.** Fleet clauses
   mean OR between clauses, AND between present facets in each clause. Splitting
   a harness condition and a configuration condition into separate `affected[]`
   alternatives changes `harness AND configuration` into `harness OR
   configuration`. This rejects the unqualified "correct" split suggested in
   options (a)/(c) of the historical `ACVE-CONSOLIDATION.md`; that document is
   retained as history, not implemented as a migration specification.
3. **Do not invent lifecycle or identity facts.** Missing fleet `status` is
   reported as `unspecified`, not silently promoted to `published`. Keep
   withdrawal timestamps, annotations, classification, evidence, and other
   native fields in their original records. A source byte hash here is not a
   canonical deployment hash, a signature, or proof of runtime identity.

The proposed schema/import step is now implemented as the draft composition
profile, with explicit conjunction and disjunction, declared source provenance,
lifecycle mapping, and deterministic imports that preserve the original bytes.
The envelope is mutable JSON whose consistency must be rechecked, not an
immutable or authenticated object. Neither legacy schema has been relabeled or
changed in place. The registry namespace and canonical repository remain
operator decisions; this packet does not decide them.

## What the checks do not establish

- Facets and predicates are **opaque atoms** in these tests. Version ranges,
  timestamp comparisons, selector binding, regex behavior, model/fallback
  semantics, permission interpretation, and missing data need separate tests.
- A whole tools facet stays atomic so normalization does not split constraints
  across tools; a permissions facet stays atomic so `requires_any` is not
  rewritten as AND. This preserves structure, not proof of their implementation.
- Upstream's exact-hash branch bypasses its predicate window in the pinned
  matcher. The candidate preserves `hash OR (requirements AND window)` to avoid
  a silent semantic change; this is not endorsement of that design.
- Runtime evaluation is not implemented. The helper's `unknown` result is not
  `false`, and a false expression is not evidence of system safety. Record
  lifecycle filtering is also not a deployment-matching function here.
- More than 16 atoms produces `unchecked`, never a structural pass. Unknown
  dialects/constraints and unsupported schema assertions are rejected. The
  stdlib validator is a documented subset, not a full JSON Schema engine.
- No live fleet safety assessment, model drift test, containment test, Lean
  proof, interoperability certification, or AGI/ASI claim follows from this work.

## Proposed repository responsibilities

These are proposed interfaces, not repository transfers or new standing roles.

| Repository family | Contribution | Reviewable handoff |
|---|---|---|
| `hummbl-formalization` | State machines, invariants, assumptions, bounded recursion/delegation models | Versioned theorem/definition IDs with explicit applicability limits |
| `hummbl-cyber` and cyber research | Threat scenarios, authorization boundaries, adversarial review, disclosure policy | Threat-to-control-to-test mappings and sanitized failure cases |
| Cyber workbench | Safe synthetic fixtures and, later, enforcement adapter tests | Reproducible expected outcomes and evidence; preflight is not containment |
| ACVE sources / candidate `hummbl-acve` | Configuration/advisory identity, affectedness semantics, lifecycle and provenance | Versioned schemas, migration evidence, conformance vectors |

Start the eventual standard with **bounded delegation and evidence integrity**:
child authority cannot exceed its parent; authority expires and can be revoked;
recursion and resource use have explicit bounds; evidence is attributable to a
configuration and policy revision. Each requirement needs a defined boundary,
an observable failure case, and reproducible conformance evidence. A proof's
assumptions must be separately checked against the actual implementation.

The draft composition profile is the narrow specification stage for this
candidate, not an adopted standard. The next gates are: (1) demonstrate at
least two independently implemented consumers against shared positive and
negative vectors, (2) resolve source-qualified namespace ownership and the
collision policy, and (3) seek outside challenge before claiming
interoperability or proposing adoption. Reference existing standards by their
exact versions after a separate standards crosswalk; do not declare
compatibility merely from similar field names or terminology.

## Historical operational correction

The old README's empty-working-directory/sweep-broken claim was explicitly
retracted by its author on the canonical bus, including the handoff at
`2026-09-26T01:34:56Z`. Later bus records distinguish findings exit status 1
(`2026-10-02T08:00:14Z`) and report task recovery
(`2026-10-02T10:00:53Z`). These are dated receipts, **not current health checks**.
The README correction removes a retracted premise; no scheduler remediation
was attempted. Recheck live task and scanner semantics before operational work.

## Checkpoint and review route

CRAB and contract-testing guided the isolated, evidence-first checkpoint.
The contract skill's `harness-routing.md` reference was not present; there is
no service endpoint in scope, so validation used the two native record schemas
and synthetic local tests instead. No service, agent, or paid evaluation was
launched. Independent non-author review remains pending; Reuben can review and
make the binding decision without another human or account approving it.

The schema/import draft is ready for independent review of the collision policy,
conjunction-preserving mapping, and proposed responsibilities. An independently
implemented consumer and runtime adapters remain separate next stages. Nothing
in these test results authorizes cutover.
