# Analysis summary: motor payment → policy — run_2026-12-05T2025Z

Status: retrospective analysis artifact; not an operational decision and not an approved recovery instruction.

## Run overview

- Journey: motor_payment_policy (journey dir: repo root exemplar)
- Mode: retrospective (draft is `activate: false`; monitoring not permitted)
- Cohort: 27 Nov 2026 10:00–12:00 IST — cutoff 4 Dec 2026 00:00 IST
- Scoped journeys: 851
- Map artifacts used: [Motor_Payment_Policy_Journey.md](../../../Motor_Payment_Policy_Journey.md), [motor_payment_policy_draft.json](../../../motor_payment_policy_draft.json)
- Evidence reused (no new BigQuery queries; salt untouched): [promise_case_classification.json](../../../promise_case_classification.json), [all_case_timings.json](../../../all_case_timings.json), [promise_outcomes_results.json](../../../promise_outcomes_results.json)

## Promise rollup

| Class | Cases |
|---|---:|
| met_fulfilment | 590 |
| met_compensation_provisional | 11 |
| open | 3 |
| at_risk | 0 |
| breach | 0 |
| no_capture_attempts_failed | 62 |
| no_capture_open_abandoned | 184 |
| money_moved_without_recorded_capture | 1 |
| evidence_insufficient | 0 |

at_risk and breach retained even when zero. Counts map 1:1 from promise_outcomes_results.json for the same cohort/cutoff.

## Top blocked transitions

| Blocked transition | Cases | Stuck-matrix guidance | Recommended queue |
|---|---:|---|---|
| pi_scheduled → pi_approved | 3 | Check inspection identifier, appointment and latest authoritative result | Inspection Operations |
| (review) no recorded capture, refund evidence exists | 1 | Verify attempt-level record behind the refund row, provider capture evidence | Human specialist |

## Unresolved owners

No-capture dispositions (246 cases): no approved owner/fallback mapping in the inactive config; `owner_recommended = unresolved`.

## Evidence and limitations

All figures come from the referenced results files (see [analysis_queries.sql](analysis_queries.sql) for provenance). Latest-snapshot semantics; per-case data salted-SHA256 pseudonymous and re-identifiable with warehouse access; per-case money amounts sensitive. Observed percentiles are not SLAs — `deadline_status` is `no_approved_deadline` throughout because no deadline is approved. The 11 provisional refund closures carry settlement as an explicit unverified gap.

## Config gaps

- Draft `activate: false`; no Journey Manager approval.
- No approved customer/step/refund deadlines (48h is illustrative only).
- Refund settlement evidence source unverified (bank/PSP confirmation missing).
- Inspection status probe unbound; side effects unchecked (GET ≠ read-only).
- No approved owner/fallback mapping.
- Proposal-history access blocked by BigQuery cost guard (≥265,076,867,072 bytes vs 15 GB cap) — pending/failure state-entry timestamps unvalidated.

## Handoff notes

- Primary handoff: [case_findings.json](case_findings.json) (schema_version 1.0) for the Supervision Agent.
- Queue view: [overdue_queue.csv](overdue_queue.csv) — 4 actionable cases (3 open inspection-pending; 1 money-moved review).
- Rollup: [promise_rollup.json](promise_rollup.json).
- The Analyst performs no assignment, alerting, or recovery; Supervision Agent assigns, Doer/human specialist executes.
