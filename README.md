# AckoOWE — ACKO OWE Journey Mapping

Evidence-backed product-journey mapping for ACKO OWE: read-only BigQuery replay, code-level lineage, disjunctive customer-promise workflow graphs with observed step timings, stuck-state checks, downstream-agent guardrails, and inactive activation drafts — plus a reusable skill that maps any product journey in the same format.

The first mapped journey is **motor car customer-initiated payment → policy issued** (`Motor_Payment_Policy_Journey.md`). Project background, roles, and current status are in [`context.md`](context.md).

## What's here

| Path | What it is |
|---|---|
| `Motor_Payment_Policy_Journey.md` | Motor payment → policy journey map: workflow graph with per-edge observed timings, promise outcomes, stuck checks, guardrails, activation gates |
| `motor_payment_policy_draft.json` | Inactive machine-readable draft (`activate: false`, all production bindings null) |
| `journey_replay_ctes.sql`, `replay_original.sql` | Shared read-only replay CTEs and the aggregate outcome rollup |
| `step_sla_analysis.sql` / `step_sla_results.json` | Per-step interval percentiles (p50/p80/p90/p95/p99) |
| `all_case_timings.sql` / `all_case_timings.json` | Per-case timings for 851 pseudonymous journeys |
| `promise_outcomes.sql`, `promise_case_classification.json`, `promise_outcomes_results.json` | Promise-level classification (policy issued OR refund processed) |
| `refund_record_age.sql` / `refund_record_age_results.json` | Refund record-age cross-check (record-update proxy, not settlement) |
| `candidate_tables.json`, `candidate_classification.csv` | BigQuery discovery: scoped candidates and classification |
| `sample_cases.sql` / `sample_cases.json`, `history_status_discovery.sql` | Representative case excerpts; blocked history query documenting the cost guard |
| `.cursor/skills/product-journey-mapper/` | The reusable **product-journey-mapper** skill: SKILL.md, output contract, evidence rules, SQL patterns, templates, validator |
| `context.md` | Project context, design decisions, verified map, handoff gaps |

## Headline results (cohort: 27 Nov 2026 10:00–12:00 IST, cutoff 4 Dec 2026, 851 scoped journeys)

- **Promise met via issuance:** 590 — S1 → S0 end-to-end p50 **188s**, p95 3,866s
- **Promise met via refund (provisional):** 11 — full-amount `refunded` PayIn records, settlement unverified; S1 → refund-arm completion p50 ≈ **3.2 days**
- **Open (inspection pending):** 3 · **No recorded capture:** 62 all-attempts-failed + 184 open/abandoned + 1 money-moved-without-recorded-capture (review)
- **At-risk / breach classes:** 0 observed (retained for monitoring)

Observed percentiles are descriptive statistics, **not SLAs**. The customer promise is disjunctive — policy issued **or** refund processed — and the refund arm needs its own deadline, Journey Manager approval, and a settlement-evidence binding before activation.

## Collaborating

- **Map a new journey:** invoke the `product-journey-mapper` skill (`.cursor/skills/product-journey-mapper/SKILL.md`) with the journey name, e.g. *"map the renewal journey"*. Outputs land in `journey-maps/<slug>/` in the fixed artifact format.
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
