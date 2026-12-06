# Assignment rules: owner → assignee, doer vs human, draft-only mode

## Resolution order

1. **Approved config mapping first.** The analyst's `owner_recommended`
   queue resolves to a concrete assignee only via the approved
   owner→assignee table in the activated config. No table → `draft_only`
   mode (plan emitted, nothing assigned).
2. **`unresolved` owners escalate.** If the analyst recorded
   `owner_recommended: unresolved`, the Supervisor cannot fix it — escalate
   to the Journey Manager with the analyst's `owner_basis` (the config gap).
3. **Never guess.** A queue name from the map's §4 is a recommendation; it
   becomes an assignee only through approval.

## Doer Agent vs human specialist

| Situation | Assignee |
|---|---|
| Breach class; money-moved-without-recorded-capture; conflicting evidence | **human_specialist** (financial approval and ambiguity policy) |
| Task requires refund creation/update, issuance/reissuance, payment change, callback/webhook replay, or customer contact | **human_specialist** — these are prohibited for Doers unless separately approved by the authorized owner and risk policy |
| Approved, registered, low-risk action for this case and workflow version (verified preconditions, scope, idempotency, audit logging) | **doer_agent** |
| Ambiguity, missing/stale evidence, or high risk after assignment | reassign to **human_specialist** with reason |

The map's §6 guardrails bind verbatim: the Supervisor cannot invoke financial,
issuance or provider endpoints on behalf of a Doer without independent
authorization, and escalates before the task deadline or on uncertainty.

## Alerts

Assignment alerts go only through approved channels, carrying the task
record and evidence references. No approved channel → recorded config gap;
the task stays `draft_unassigned`/`assigned` without notification rather
than using an unapproved side channel.

## Draft-only mode

Draft-only is the default until the Journey Manager approves: the
owner→assignee mapping, task-type→recovery-SLA table, alert channels, and
recheck cadence/probes. In draft-only mode Steps 2–4 still run and emit the
full ledger/queue/recheck plan, but with `status: draft_unassigned`, no
alerts, and no task-system writes.

## SLA discipline

- The **recovery task SLA** (per task type, from approved config) is
  separate from the **customer promise deadline** and per-step deadlines.
- Retries and reassignments preserve the original customer deadline —
  the ledger carries it unchanged for the task's life.
- No approved SLA → `recovery_sla: null` with
  `no_approved_recovery_sla`; tracking falls back to recheck cadence only.
