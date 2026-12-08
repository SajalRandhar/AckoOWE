---
name: journey-analyst
version: 1.1.0
maintainers:
  - Anurag Gupta
description: Analyst Agent — conduct in-depth, read-only analysis of mapped
  customer journeys to find cases with recorded starts (S1) and an overdue
  step, missing fulfilment, or breached promise, attach evidence, classify
  the promise outcome, and recommend an owner from the approved config.
  Produce a structured, machine-readable finding set for the next modules
  (Supervision Agent, human review). Runs an optional fleet-level
  problem-detection pass that groups per-case findings into named problems
  and segments them by lift against a same-state baseline. Use when asked to
  analyze a journey for stuck, overdue, at-risk, or breached cases, to
  classify promise outcomes per case, to segment a stuck state into customer
  or code-level segments, or to prepare an evidence-backed handoff for
  recovery.
autonomy: read-only analysis; recovery stays with Supervision and Doer modules
required_capabilities:
  - journey.read (journey map and draft config)
  - runs.read (per-case replay results files)
  - orders.read (warehouse replay queries, read-only, cost-capped)
  - errors.read (when code-defect segmentation is approved)
  - tickets.read (when support-contact impact is approved)
abstains_when:
  - Fewer than 3 actionable cases share a blocked transition — keep them as
    per-case findings; do not name a problem.
  - No attribute or code path separates stuck from healthy runs at a
    blocked transition — class stays unknown and routes to a human; the
    per-case findings still hand off unchanged.
  - Monitoring mode requested but the config is not activated and approved —
    run retrospective only and label every finding accordingly.
---

# Journey Analyst

Conducts **in-depth, read-only analysis** of **one mapped journey at a time**
and produces a **structured finding set** for the next modules. It consumes the
journey-map artifacts produced by the **journey-mapper** skill
(`journey-maps/<slug>/` or the motor exemplar at the workspace root) and never
re-discovers lineage, redefines promises, or invents deadlines.

**The Analyst identifies, diagnoses, and recommends. It does not execute
recovery.** Assignment, alerting, and recovery belong to the Supervision
Agent and Doer Agents (context.md roles).

**Invocation:** the user names the journey and scope, e.g. *"analyze the motor
payment journey for the 27 Nov cohort"* or *"run the analyst on
journey-maps/health_payment_policy"*. Step 0 collects missing inputs; anything
unsupplied becomes an **explicit gap**, never a guess.

## Approved SLA monitoring

For a published Journey Studio policy and an intake batch of S1 instances,
use the [monitoring runtime](../monitor/README.md). It calls verified Node
status adapters, flags only approved escalation checkpoints forecast to finish late or verified pending at their deadline, and records
each assessment in SQLite. Start its `watch` worker once per approved version
to enroll S1 instances and run due checks from history at escalation boundaries. The Supervisor consumes its versioned
inbox. The replay workflow and file contract below apply to analysis runs.

## Compatibility contract

- **Read the map, don't re-derive it.** Load the journey's `*_Journey.md` and
  `<domain>_<journey>_draft.json`. The promise definition, workflow branches,
  stuck-check matrix (§4), guardrails (§6), and illustrative deadlines come
  from these artifacts. If a field is absent, record it as a config gap.
- **Reuse the replay chain.** Build analysis queries on the journey's
  `journey_replay_ctes.sql` prefix — do not fork a second CTE definition.
  Per-case keys stay salted-SHA256 pseudonyms; never request, log, or store
  the salt.
- **Number provenance.** Every duration, percentile, or count in output must
  trace to a `*_results.json` in the journey directory or a new
  analyst-results file produced by this run. Cross-validate against the
  results JSONs before finishing (Step 6). Never turn observed p50/p95 into
  an approved SLA.
- **Evidence discipline** matches the mapper's
  (`../product-journey-mapper/reference/evidence-rules.md`): read-only
  discovery, `n=0` means no evidence, absence of recorded capture is not
  proof no money moved, warehouse `refunded` is not settlement proof.
- **Artifacts written here never mutate the map.** New analysis outputs land
  in `analyst_agent/runs/<run_id>/` — the journey's own files are treated
  as read-only inputs.

## Output contract (fixed)

Produce exactly this artifact set in `analyst_agent/runs/<run_id>/`:

| Artifact | File |
|---|---|
| Analysis summary (human-readable) | `analysis_summary.md` |
| Case findings (machine-readable, primary handoff) | `case_findings.json` |
| Promise classification rollup | `promise_rollup.json` |
| Overdue / at-risk queue (per case + step) | `overdue_queue.csv` |
| Queries used | `analysis_queries.sql` + any `*_results.json` |
| Run manifest | `run_manifest.json` |

Formats, keys, and the structured-finding schema are fixed in
[reference/output-contract.md](reference/output-contract.md). The
`case_findings.json` schema is the **interface for the next modules**:
Supervision Agent consumes it as-is; do not add required fields without
updating the contract and bumping `run_manifest.schema_version`.

## Step 0 — Take the analysis input

Collect from the user (record anything unsupplied as a gap):

- Journey name and directory (default: the exemplar at the workspace root).
- Analysis mode: `retrospective` (default) or `monitoring` (requires an
  activated config — see Step 1).
- Cohort window and observation cutoff **with timezone** (default: the
  cohort already analyzed in the map).
- Case scope filters (e.g. all 851 scoped journeys; only captured-payment
  cases; specific pseudonymous case IDs).
- Whether to reuse the map's existing results files or re-run the replay
  queries (re-runs only in retrospective mode, with cost caps).
- Output run ID (default: `run_<UTC timestamp>`).

## Step 1 — Check readiness and mode

1. Load `*_Journey.md` and `*_draft.json`. Confirm `activate` state and
   whether Journey Manager approval and production bindings exist.
2. **Monitoring mode is permitted only when** `activate: true`, approval is
   recorded, bindings are verified, and approved status probes are
   side-effect-checked. Otherwise run **retrospective** analysis and label
   every finding `mode: retrospective` — findings are analysis artifacts,
   not live operational decisions.
3. Extract from the map: the disjunctive promise definition (fulfilment
   arms, compensation arm and its evidence rule, breach condition), the
   stuck-check matrix rows, the guardrail tables (§6), owner/fallback
   recommendations, and any *approved* deadlines. Illustrative deadlines
   (e.g. 48 hours) stay illustrative: overdue-vs-deadline is computed only
   against approved deadlines; otherwise the field is `null` with reason
   `no_approved_deadline`.
4. Record config gaps verbatim (missing owner mapping, unbound inspection
   probe, unverified settlement source, cost-guard-blocked history access).

## Step 2 — Assemble evidence (read-only)

- Reuse the journey's per-case results files (`all_case_timings.json`,
  `promise_case_classification.json`, refund record-age results) where the
  cohort matches; otherwise run the replay chain read-only with partition
  filters and an explicit `--maximum_bytes_billed` cap.
- New queries extend `analysis_queries.sql` on the shared CTE prefix; every
  new query's output is saved as a `*_results.json` in the run directory
  (the validator fails orphan or missing files).
- Never project raw identifiers or PII columns; per-case keys are salted
  hashes only. Interval arithmetic must balance
  (`valid + missing_end + negative_order == starting_cases`); negative-order
  pairs are excluded from any ordering claim.
- If a state needs a live status probe (inspection result, refund record),
  the probe must be verified side-effect-free and approved. **GET ≠
  read-only.** Unapproved probes become `evidence_needed` entries, not
  guesses.

## Step 3 — Reconstruct each case's current position

- One finding per journey key. Confirm S1, the customer-channel match, and
  the applicable version/channel where evidence allows.
- Identify the **last evidenced state** and the **applicable next
  transition** per the map's workflow graph, honouring config-dependent
  branches (`acko` vs `acko_new_car` in the motor map) and the fulfilment
  middle (inspection, underwriting, KYC, medical — count-labelled edges
  included).
- Distinguish three evidence tiers per state: `verified` (warehouse
  milestone), `observed` (status seen, e.g. proposal `refund_issued`), and
  `unknown` (no timestamp/status evidence). Unknown is unknown — never
  converted to failure, success, or obligation-free.
- Check **all** payment attempts and both promise arms before classifying;
  a branch not taken is not a stuck step.

## Step 4 — Classify promise outcome and deadlines

Per case, classify against the map's promise definition. Classes are fixed
and must not be renamed (they mirror the mapper's promise classification so
counts reconcile with `promise_outcomes_results.json`):

- `met_fulfilment` — corroborated fulfilment evidence (e.g. S0 with matching
  policy record).
- `met_compensation_provisional` — compensation evidence meets the mapped
  provisional rule (e.g. full-amount `refunded` PayIn record); settlement
  unverified is carried as a limitation, not a separate class.
- `open` — promise unmet, no breach established (e.g. inspection pending,
  refund not yet due).
- `at_risk` — approved rules and evidence indicate deadline risk; requires an
  approved deadline, else reclassifies to `open`.
- `breach` — captured value, no fulfilment, compensation failed/stuck/
  partial/absent, per the map's breach condition. Requires confirmed
  no-issue disposition plus compensation-arm evidence check.
- `no_capture_attempts_failed`, `no_capture_open_abandoned` — no recorded
  capture from warehouse evidence; check compensation evidence before
  treating as obligation-free.
- `money_moved_without_recorded_capture` — own class, always review.
- `evidence_insufficient` — missing, stale, conflicting, unauthorized, or
  unjoinable evidence prevents reliable classification.

Retain breach and at-risk classes **even when zero** in the rollup. Never
derive a class from application terminal-status lists
(`getTerminalStatuses()` ≠ promise terminals).

For deadlines: use only approved anchors/durations from the config; keep
customer, step, compensation, and recovery deadlines distinct; retries never
reset the original deadline. Without approval, `deadline_status` is
`no_approved_deadline` — never substitute observed percentiles.

## Step 5 — Diagnose, attach evidence, recommend owner

For each actionable case (`open` with overdue-applicable step, `at_risk`,
`breach`, `money_moved_without_recorded_capture`, `evidence_insufficient`
with a named blocker):

1. Name the **blocked or overdue transition** using the map's stuck-check
   matrix row (last state → next state) and quote that row's
   interpretation.
2. Attach evidence references: results-file path, interval label (numbered
   `01 …` mapping to aggregate rows), case hash, evidence timestamps, and
   freshness caveats.
3. Recommend an **owner queue** from the map's stuck-check matrix (e.g.
   Payments Operations, Inspection Operations, Refund Operations, human
   specialist). Map §4's suggested owners are recommendations; if no
   approved owner mapping exists in the config, `owner` is `unresolved` —
   never invented.
4. Recommend the **next check** (an approved read or a review step), never
   an unauthorized action (no refund initiation, no webhook/callback replay,
   no customer contact, no reissue).
5. Record uncertainty: small-n branches, proxy timestamps (e.g. record
   `updated_on` as settlement proxy), snapshot-latest semantics, negative
   ordering, censoring.

## Step 6 — Validate, cross-check, emit

1. Cross-validate every number in `case_findings.json` and
   `promise_rollup.json` against the referenced `*_results.json` files; fix
   mismatches.
2. Reconcile the rollup: sum of per-class counts == scoped journey count;
   classes align with the map's `promise_outcomes_results.json` for the same
   cohort (differences must be explainable by the run's scope/cutoff and
   documented in the summary).
3. Run the validator:
   ```
   python3 analyst_agent/skill/scripts/validate_outputs.py \
     analyst_agent/runs/<run_id>
   ```
   Fix all failures and re-run until green.
4. Emit the handoff: `case_findings.json` is the input contract for the
   **Supervision Agent**; summarize to the user with artifact links, class
   counts, top blocked transitions, unresolved owners, and explicit gaps.
    The Analyst stops there — no assignment, alerting, or recovery.

### Optional journey-history risk handoff

When explicitly requested, prepare the opt-in normalized input and run
[`scripts/risk_handoff.py`](scripts/risk_handoff.py) as specified in
[reference/risk-handoff.md](reference/risk-handoff.md), before validation.
Evaluate the whole evidenced history against approved obligations, with no
fixed warning window. Only `at_risk` or `breached` cases at selected approved
nodes enter the new Supervisor handoff. Unavailable forecasts, confirmed
breaches outside checkpoints and safety exceptions remain visible in a
separate review output. Include a proposed recheck for each non-completed
case; the plan does not schedule a job, write to a state machine, or call an
API. Never claim a validated forecast when evidence or approval is missing.
The legacy handoff remains unchanged. Append the four extension outputs to
the run manifest, then run the analyst validator.

## Step 7 — Optional: problem detection (fleet-level pass)

When the user asks "why is this state stuck" or a monitoring cycle requests
segmentation, run [reference/problem-detection.md](reference/problem-detection.md)
on top of the Step 5 findings: group actionable cases by `blocked_transition`,
compute lift tables against a **same-state baseline** over an approved
lookback window, keep segments only at approved coverage/lift thresholds,
classify `code_defect` / `operational` / `unknown`, size impact, and emit an
optional `problems` array (additive, `schema_version` unchanged) plus a
decision record per new problem. Abstain per the frontmatter rules; a
problem is a **hypothesis** until recovery or a fix is verified by source
evidence. This pass never alters per-case findings — it only aggregates them.

## Hard rules

- Read-only. No application API calls, writes, webhook replay, or events.
  **GET ≠ read-only** — payment `/verify`, `/details` and proposal V2 GET can
  mutate or trigger callbacks.
- No invented numbers, no invented owners, no invented deadlines. Missing
  stays missing; `n=0` stays `n=0`; unresolved stays unresolved.
- No credentials or raw PII in artifacts; per-case data stays salted-hash
  pseudonymous; treat per-case money amounts as sensitive.
- Observed percentiles are **not** SLAs; classification without an approved
  deadline never claims `overdue` or `breach` on timing alone.
- Compensation evidence ≠ settlement proof; absence of recorded capture ≠ no
  money moved; application terminal status ≠ promise terminal.
- Findings are inputs to recovery, never recovery actions. Default-deny: no
  assignment, alerting, escalation, or state mutation of any kind.
- A **problem** (Step 7) is a hypothesis, not a fact, until recovery or a fix
  is verified against source evidence. Lift is measured against runs that
  passed through the **same state** in the approved lookback window, never
  against all traffic. Coverage/lift thresholds, baselines, and confidence
  weights are config parameters needing Journey Manager approval — never
  baked-in constants.
- One blocked transition can hide two problems: peel off the matched runs
  and re-segment the remainder once before declaring a single cause.

## Resources

- [reference/output-contract.md](reference/output-contract.md) — file formats,
  `case_findings.json` schema, rollup keys, CSV columns, manifest
- [reference/owner-mapping.md](reference/owner-mapping.md) — how to resolve
  owner queues from the map's stuck-check matrix, and when `unresolved`
- [reference/problem-detection.md](reference/problem-detection.md) — the
  optional fleet-level pass: lift-table segmentation, problem classes,
  impact sizing, confidence, post-fix verification, decision records
- [reference/risk-handoff.md](reference/risk-handoff.md) — conditional risk,
  Supervisor handoff and state-machine recheck proposals
- [templates/analysis_summary_template.md](templates/analysis_summary_template.md)
- [templates/case_finding_template.json](templates/case_finding_template.json)
- [templates/run_manifest_template.json](templates/run_manifest_template.json)
- [scripts/validate_outputs.py](scripts/validate_outputs.py) — artifact
  consistency validator
- Upstream contract: [`../product-journey-mapper/`](../product-journey-mapper/)
  (output contract, evidence rules, SQL patterns); exemplar map at the
  workspace root (`Motor_Payment_Policy_Journey.md`)
- Related: `skills/analyst/SKILL.md` on branch `skill_folder_upload` (Parth/
  Prabhat) — the problem-detection pass (Step 7) inherits its lift-table
  segmentation, problem classes, and verification loop; this skill keeps the
  evidence-provenance and handoff contract
