# AckoOWE — ACKO OWE Journey Mapping

Evidence-backed product-journey mapping for ACKO OWE: read-only BigQuery replay, code-level lineage, disjunctive customer-promise workflow graphs with observed step timings, stuck-state checks, downstream-agent guardrails, and inactive activation drafts — plus a reusable skill that maps any product journey in the same format.

The first mapped journey is **motor car customer-initiated payment → policy issued** (`Motor_Payment_Policy_Journey.md`); the second — **retail health payment → policy** — is in [`journey-maps/health_payment_policy/`](journey-maps/health_payment_policy/). Project background, roles, and current status are in [`context.md`](context.md).

## What's here

| Path | What it is |
|---|---|
| `Motor_Payment_Policy_Journey.md` | Motor payment → policy journey map: workflow graph with per-edge observed timings, promise outcomes, stuck checks, guardrails, activation gates |
| `motor_payment_policy_draft.json` | Inactive machine-readable draft (`activate: false`, all production bindings null) |
| `journey-maps/health_payment_policy/` | Second mapped journey: **health payment → policy**, same artifact format — adds the underwriting middle (STP/tele-mer eligibility, PPMC home/lab tests) as count-labelled edges |
| `journey_replay_ctes.sql`, `replay_original.sql` | Shared read-only replay CTEs and the aggregate outcome rollup |
| `step_sla_analysis.sql` / `step_sla_results.json` | Per-step interval percentiles (p50/p80/p90/p95/p99) |
| `all_case_timings.sql` / `all_case_timings.json` | Per-case timings for 851 pseudonymous journeys |
| `promise_outcomes.sql`, `promise_case_classification.json`, `promise_outcomes_results.json` | Promise-level classification (policy issued OR refund processed) |
| `refund_record_age.sql` / `refund_record_age_results.json` | Refund record-age cross-check (record-update proxy, not settlement) |
| `candidate_tables.json`, `candidate_classification.csv` | BigQuery discovery: scoped candidates and classification |
| `sample_cases.sql` / `sample_cases.json`, `history_status_discovery.sql` | Representative case excerpts; blocked history query documenting the cost guard |
| `.cursor/skills/product-journey-mapper/` | The reusable **product-journey-mapper** skill: SKILL.md, output contract, evidence rules, SQL patterns, templates, validator |
<<<<<<< Updated upstream
| `mcp-server/` | Shared **acko-owe-data** MCP server: guarded read-only BigQuery + read-only GitHub + the validator as agent tools — one connection replaces per-person `gh`/`bq` credential setup |
=======
| `supervisor_agent/` | The **Supervision Agent**: `supervisor_agent/skill/` is the reusable **journey-supervisor** skill — consumes analyst `case_findings.json`, builds one task per actionable case, resolves assignees via the approved owner mapping (draft-only until approved), tracks the recovery SLA, rechecks via approved probes, and reassigns/escalates; emits `task_ledger.json` / `assignment_queue.csv` / `escalations.json` / `recheck_log.json` under `supervisor_agent/runs/<run_id>_s/`. Orchestration only — no financial, issuance, provider or customer-facing actions |
| `analyst_agent/` | The **Analyst Agent**: `analyst_agent/skill/` is the reusable **journey-analyst** skill (Analyst Agent): in-depth read-only per-case analysis of a mapped journey — promise classification, blocked/overdue transitions, evidence attachment, owner recommendation — emitting the structured `case_findings.json` handoff for the Supervision module |
>>>>>>> Stashed changes
| `context.md` | Project context, design decisions, verified map, handoff gaps |

## Headline results (cohort: 27 Nov 2026 10:00–12:00 IST, cutoff 4 Dec 2026, 851 scoped journeys)

- **Promise met via issuance:** 590 — S1 → S0 end-to-end p50 **188s**, p95 3,866s
- **Promise met via refund (provisional):** 11 — full-amount `refunded` PayIn records, settlement unverified; S1 → refund-arm completion p50 ≈ **3.2 days**
- **Open (inspection pending):** 3 · **No recorded capture:** 62 all-attempts-failed + 184 open/abandoned + 1 money-moved-without-recorded-capture (review)
- **At-risk / breach classes:** 0 observed (retained for monitoring)

Observed percentiles are descriptive statistics, **not SLAs**. The customer promise is disjunctive — policy issued **or** refund processed — and the refund arm needs its own deadline, Journey Manager approval, and a settlement-evidence binding before activation.

**Health payment → policy** (cohort: 19 Nov 2026 10:00–12:00 IST, cutoff 4 Dec 2026; 112 scoped journeys — added in PR #1, [`journey-maps/health_payment_policy/`](journey-maps/health_payment_policy/)):

- **Promise met via issuance:** 4 — S1 → S0 p50 344,349s (≈ 4.0 days), p95 991,193s · **via refund (provisional):** 5 — S1 → refund-arm completion p50 385,274s (≈ 4.5 days)
- **Open:** 5 paid with neither arm evidenced · **No recorded capture:** 16 all-attempts-failed + 26 open/pending · **Renewal/instalment (outside the fresh-issuance denominator):** 55 · **Unclassifiable:** 1
- **Key finding:** the proposal version machine writes nothing after payment starts; the underwriting middle (STP/TELEMER eligibility, PPMC home/lab tests) is observable only in `health_risk_assessment_proposal_dim` and `Health.health_risk_assessment`, so those edges are count-labelled, not timed. KYC stays an activation gate — no joinable surface for the current proposal ID space.

## Collaborating

- **Map a new journey:** invoke the **journey-mapper** skill (`.cursor/skills/product-journey-mapper/SKILL.md`) with the journey name, e.g. *"map the renewal journey"*. Outputs land in `journey-maps/<slug>/` in the fixed artifact format. Before calling a graph complete, run the mandatory fulfilment-middle sweep ([`reference/middle-layer-discovery.md`](.cursor/skills/product-journey-mapper/reference/middle-layer-discovery.md)) — the health mapping's v1 graph omitted the entire underwriting middle, and this second pass is what caught it.
<<<<<<< Updated upstream
- **Connect the shared data server:** [`mcp-server/`](mcp-server/README.md) centralizes the two connections discovery needs — BigQuery and GitHub — behind one guarded, read-only MCP endpoint, so nobody wires personal warehouse credentials anymore. The evidence rules are enforced **in code** (single `SELECT`/`WITH` only; a dry run must fit the byte budget before anything executes; PII-named columns only pass inside `SHA256(...)`; `job_id` + console URL on every response), and the validator ships as the `validate_journey_outputs` tool. Local stdio and one-URL Cloud Run deployment are documented in [`mcp-server/README.md`](mcp-server/README.md).
=======
- **Supervise an analyst run:** invoke the **journey-supervisor** skill (`supervisor_agent/skill/SKILL.md`), e.g. *"supervise run_2026-12-06T0936Z"*. Validate with `python3 supervisor_agent/skill/scripts/validate_outputs.py supervisor_agent/runs/<run_id>_s`. Tasks are assignments, not executed recovery actions; Doer/human specialists act under their own capabilities.
- **Analyze a mapped journey:** invoke the **journey-analyst** skill (`analyst_agent/skill/SKILL.md`) with the journey and scope, e.g. *"analyze the motor payment journey for the 27 Nov cohort"*. Outputs land in `analyst_agent/runs/<run_id>/` and never modify the map; validate with `python3 analyst_agent/skill/scripts/validate_outputs.py analyst_agent/runs/<run_id>`. The Analyst identifies and recommends only — no assignment, alerting, or recovery.
>>>>>>> Stashed changes
- **Validate any change:**
  ```
  python3 .cursor/skills/product-journey-mapper/scripts/validate_outputs.py <dir>
  ```
  The motor exemplar at the repo root passes unchanged; keep every journey's outputs green before opening a PR.
- **Extend the motor map:** follow the output contract (`.cursor/skills/product-journey-mapper/reference/output-contract.md`); never invent numbers — missing evidence stays `n=0` / null.
- **Read-only discipline:** discovery touches only warehouse SELECTs, metadata listings, and source code. No application API calls, writes, webhook replay, or events. **GET ≠ read-only** (payment `/verify`, `/details` and the proposal V2 GET can mutate or trigger callbacks).

## Data caveats

- This repository is **public by owner decision (2026-12-04)**. Per-case files use salted-SHA256 pseudonyms that are re-identifiable with internal warehouse access; the per-run salt is **not** committed. Treat per-case money amounts as sensitive.
- No credentials, tokens, API keys, or customer PII are stored here.
- Warehouse `refunded` status evidences a refund record, **not** bank-settlement proof. The activation draft stays `activate: false` until production bindings are verified and Journey Manager approves.
