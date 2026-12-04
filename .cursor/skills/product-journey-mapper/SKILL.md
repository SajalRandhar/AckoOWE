---
name: product-journey-mapper
description: Map any product journey end-to-end (payment-to-policy, claim settlement, renewal, onboarding, cancellation) into the standard evidence-backed artifact set: warehouse discovery with table shortlist and lineage, code-level API/event/state inventory, disjunctive customer-promise workflow graph with per-edge and end-to-end observed SLA percentiles, stuck-state checks, downstream-agent guardrails, and an inactive machine-readable draft. Use when the user asks to map, document, or analyze a product or customer journey, its states, APIs, events, handoffs, stuck points, or step SLAs, or names a journey to map.
---

# Product Journey Mapper

Maps **one product journey at a time**, read-only, from a customer-visible start state to promise-met end state(s), in the fixed output format defined by [reference/output-contract.md](reference/output-contract.md). The reference exemplar is the motor mapping at this workspace root (`Motor_Payment_Policy_Journey.md` and its supporting files); match its format exactly and change only the journey-specific content. The exemplar root passes the Step 8 validator unchanged.

**Invocation:** the user names the journey to map (e.g. "map the claim intimation-to-settlement journey" or invokes the skill directly with the journey as input). Step 0 collects the remaining inputs, using the question tool where choices help; anything the user cannot supply becomes an **explicit gap** in the artifacts, never a guess.

## Output contract (fixed)

Produce exactly this artifact set in the output directory (default `journey-maps/<journey-slug>/`, or wherever the user directs):

| Artifact | File |
|---|---|
| Mapping document (7 fixed sections) | `<Domain>_<Journey>_Journey.md` (PascalCase) |
| Inactive machine-readable draft | `<domain>_<journey>_draft.json` (lowercase snake) |
| Candidate tables | `candidate_tables.json` |
| Candidate classification | `candidate_classification.csv` |
| Shared replay CTEs | `journey_replay_ctes.sql` |
| Aggregate outcome rollup | `replay_original.sql` |
| Interval percentiles | `step_sla_analysis.sql` + `step_sla_results.json` |
| Per-case timings | `all_case_timings.sql` + `all_case_timings.json` |
| Promise classification | `promise_outcomes.sql` + `promise_case_classification.json` + `promise_outcomes_results.json` |
| Compensation-arm record age (when a compensation arm exists, e.g. refunds) | `<arm>_record_age.sql` + `<arm>_record_age_results.json` |
| Representative case samples (optional, support §5 examples) | `sample_cases.sql` + `sample_cases.json` |

Required sections, JSON keys and rules are fixed: [reference/output-contract.md](reference/output-contract.md).

## Step 0 — Take the journey input

Collect from the user (use the question tool for choices; anything unknown becomes an **explicit gap**, never a guess):

- Product and journey name, start state (S1) and promise-met end state(s).
- **Promise arms**: each fulfilment arm (e.g. policy issued), any **compensation arm** (e.g. refund processed successfully, with its evidence definition), and the **breach condition** (captured value, no fulfilment, compensation failed/stuck/partial/absent).
- Journey key (one row per customer journey, e.g. `proposal_ekey`) and attempt/fact key.
- Cohort creation window and observation cutoff **with timezone**; any approved SLA (default: none — deadlines stay illustrative).
- Warehouse project/location and datasets to scope; repos believed to own the states.
- Output directory.

## Step 1 — Read-only discovery

- Warehouse metadata search for candidate objects by name patterns from the states and promise (record the total matched count; it is a name search, not a source list). Save the scoped subset to `candidate_tables.json`.
- Classify every candidate into `core_replay`, `support_candidate`, `lineage_upstream`, `telemetry_not_core`, `derived_candidate`, `unresolved_candidate` with a reason and next check → `candidate_classification.csv`. Exclude only with evidence; unresolved stays unresolved.
- Trace lineage through checked-in transform models (pinned-commit links), source→bronze→silver→product; then map warehouse tables to **native** tables via ORM entities in shallow clones at pinned commits. Never assert identity from names.
- Record the state enum(s), state-machine configs per channel/version, routes, events, and scheduled jobs that read or write the relevant rows.
- Attempt physical-source verification (ingestion/catalog listings). On `PERMISSION_DENIED`, record it verbatim as a blocker in §2 of the document; do not retry or work around.
- Evidence discipline: [reference/evidence-rules.md](reference/evidence-rules.md).

## Step 2 — States, promise, workflow graph

- Enumerate states from code configs **and** statuses actually observed in the cohort; branches are config/version-dependent — label them as such.
- Define the **disjunctive promise**: fulfilment arm(s) OR compensation arm. The compensation arm closes only on its own evidence (e.g. `refunded` record covering the full captured amount), and settlement proof is a separate, explicitly-unverified gap. Add the **no-capture caveat**: absence of recorded success is not proof no value moved — check compensation evidence before treating a journey as obligation-free. Application "terminal status" lists are not promise terminals.
- Build the mermaid flowchart: every state and branch, the breach edge (dashed), and two promise-met terminal nodes carrying the S1 end-to-end timings.

## Step 3 — Read-only replay and measurement

- Build the queries from [reference/sql-patterns.md](reference/sql-patterns.md): shared CTE prefix (`journey_replay_ctes.sql`), outcome rollup (`replay_original.sql`), interval percentiles (`step_sla_analysis.sql`), per-case timings, promise classification, and the compensation-arm record-age query.
- Run read-only with partition/date filters and an explicit `--maximum_bytes_billed` cap; never project raw identifiers or PII columns.
- Per-case files use salted hashes (`TO_HEX(SHA256(CONCAT('<salt>:', key))))`); choose a fresh salt per run, never log it, and treat hashes as re-identifiable. Keep interval labels numbered (`01 …`) so per-case `negative_order_interval_ids` map back to aggregate rows.
- Enforce interval arithmetic: for every interval row, `valid + missing_end + negative_order == starting_cases`. Negative-order pairs are excluded from percentiles at full precision even when whole-second rounding shows `0`.
- Percentiles: p50 headline, p95 secondary (threshold convention), p80/p90/p99 in tables; **mean is forbidden** (heavy tails). For n < 30 compute exact percentiles locally and mark them descriptive-only. `n=0` means **no timestamp evidence**, never zero duration.
- Promise classification must verify the compensation arm by record join **and amount coverage**, and split: met (fulfilment), met-provisional (compensation evidence, settlement unverified), open, no-capture classes, money-moved-without-recorded-capture (own class), and at-risk/breach classes (keep them even when zero).

## Step 4 — Edge timings on the graph

Label **every** edge with `p50 X (p95 Y, n=Z)` or an explicit no-evidence marker (`no … timestamps`, `anchor absent`, `none observed`). The two promise-met terminal nodes carry S1 end-to-end timings for both arms. Add the statistic rationale paragraph (why p50+p95, why not the mean). Then **programmatically cross-validate every number** in the graph against the results JSONs before finishing; fix mismatches.

## Step 5 — Stuck-check matrix (§4)

One row per state and branch, plus: the breach row (value captured, no fulfilment, compensation failed/stuck/partial/absent), the money-moved-without-recorded-capture row, and a terminal-state row that re-checks the compensation arm before closing. Suggested owner queues are recommendations, not verified assignments.

## Step 6 — Guardrails for downstream agents (§6)

Default-deny. Per-agent permitted/prohibited table (mapping, analyst, supervision, doer, human); dangerous GETs (state-changing reads) listed explicitly; restricted operations (webhook replay, compensation initiation/update, fulfilment execution, callback replay, state-refresh writes); cURL examples are documentation only and never executable; close with the enforcement-needed list.

## Step 7 — Assemble artifacts

Fill [templates/journey_map_template.md](templates/journey_map_template.md) and [templates/draft_template.json](templates/draft_template.json). The draft must have `activate: false`, `approval: null`, all `production_bindings` null until verified, and the promise/safety/guardrails objects. Summarize to the user with artifact links, unresolved gaps, and activation blockers.

## Step 8 — Validate and fix until green

```
python3 .cursor/skills/product-journey-mapper/scripts/validate_outputs.py <output_dir>
```

Run from the workspace root (or pass the script's absolute path). Fix all reported failures and re-run until it passes. The validator checks JSON validity, per-case row and hash parity, interval arithmetic, percentile consistency, promise-count agreement, draft inactivity, CSV headers, required document sections, document timing figures against the results files, and leftover placeholders. The exemplar at the workspace root passes it unchanged — if a new journey's output cannot pass, the output (or an assumption baked into it) is wrong, not the validator.

## Hard rules

- Read-only discovery. No application API calls, no writes, no webhook replay. **GET ≠ read-only** — verify side effects before treating any endpoint as a probe.
- No credentials or raw PII in artifacts; minimum necessary fields; hashes are pseudonyms and stay access-controlled.
- No invented numbers: missing stays missing, `n=0` stays `n=0`, unverified stays unverified, snapshots are latest-row not point-in-time, timelines are latest-entry not event history.
- Observed percentiles are **not** SLAs; the overall deadline, per-step deadlines and a **separate compensation-arm deadline** require Journey Manager approval; retries never reset the original deadline.
- Compensation arm ≠ fulfilment failure, and compensation evidence ≠ settlement proof.
- The draft stays inactive until every production binding, probe side-effect check and control in §7 is verified.

## Resources

- [reference/output-contract.md](reference/output-contract.md) — exact file formats, sections and JSON keys
- [reference/evidence-rules.md](reference/evidence-rules.md) — evidence discipline details
- [reference/sql-patterns.md](reference/sql-patterns.md) — parameterized SQL skeletons
- [templates/journey_map_template.md](templates/journey_map_template.md) — mapping document skeleton
- [templates/draft_template.json](templates/draft_template.json) — draft JSON skeleton
- [scripts/validate_outputs.py](scripts/validate_outputs.py) — artifact consistency validator
- Exemplar (this workspace root): `Motor_Payment_Policy_Journey.md`, `motor_payment_policy_draft.json`, `step_sla_results.json`, `promise_outcomes_results.json`, `all_case_timings.json`
