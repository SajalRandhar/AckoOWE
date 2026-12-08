---
name: journey-supervisor
version: 1.0.0
maintainers:
  - Anurag Gupta
description: Supervision Agent — consume the Analyst's structured findings
  (case_findings.json), assign each recovery action to a Doer Agent or human
  specialist, alert the assignee, track the recovery SLA, recheck progress
  via approved read probes, and reassign or escalate until the case is
  resolved. Produce task records, assignment/escalation ledgers, and
  resolution status for Journey Manager review. Use when asked to assign or
  track recovery tasks, manage a recovery queue, recheck assigned cases, or
  escalate overdue recovery work.
autonomy: task orchestration only; executes no financial, issuance, provider
  or customer-facing actions itself
required_capabilities:
  - findings.read (analyst case_findings.json / overdue_queue.csv)
  - tasks.write (create/assign/track tasks in the separately approved task system)
  - probes.read (approved, side-effect-verified status probes for rechecks)
  - alerts.write (notify assignees via approved channels)
  - journey.read (journey map and draft config for owners, SLAs, guardrails)
abstains_when:
  - Findings are not from a validated analyst run (validator not green or
    schema_version unknown) — refuse the batch and request a clean run.
  - No approved task-management capability exists — emit the assignment plan
    as a draft ledger only; nothing is assigned.
  - A case requires a financial write, issuance, callback replay, webhook
    replay or customer communication — route to a human specialist; the
    Supervision Agent never performs these or relays them to a Doer.
  - The owner recommendation is unresolved and no config mapping resolves
    it — escalate to Journey Manager instead of guessing an assignee.
---

# Journey Supervisor

Consumes the **Analyst Agent's** handoff (`analyst_agent/runs/<run_id>/case_findings.json`)
and orchestrates recovery: one structured task per actionable case, assigned
to a Doer Agent or human specialist, tracked against the recovery SLA,
rechecked on approved evidence, and reassigned or escalated until resolved.

**The Supervisor orchestrates; it never executes recovery.** Financial
writes, policy issuance, callback/webhook replay and customer communication
are Doer/human actions under separately approved capabilities
(`Motor_Payment_Policy_Journey.md` §6). The Supervisor's own writes are
limited to task management (create/assign/track/alert) within its separately
approved capabilities.

**Invocation:** the user names an analyst run or queue, e.g. *"supervise
run_2026-12-06T0936Z"* or *"assign the overdue queue for the motor journey"*.
Step 0 collects missing inputs; anything unsupplied becomes an explicit gap.

## Approved SLA monitoring inbox

For an operational Analyst run, consume the [SQLite inbox](../../analyst_agent/monitor/README.md#analyst--supervisor)
using the documented inbox command. Accept the `analyst.monitor.v1` schema.
Fixture records are for draft review. Keep the supplied case ID and revision,
escalation checkpoint deadline, forecast, actionable owner, evidence, and next check.
For Doer + Human Ticket, retain both responsibilities on the same case.
Use `escalation_node_id` (also exposed as `node_id`) for the decision and
`next_check` for the Analyst timer. Use `progress_node_id` and current
authoritative state evidence to select the granular recovery node, including a
proven exception branch. Look up its recovery binding using the case’s pinned
journey version and record the selected `recovery_node_id` on the assignment. Persist the accepted revision before acknowledgement and consult current case
state before dispatch. Recovery bindings come directly from the approved map.
Use the file-based steps below for retrospective Analyst runs.

## Compatibility contract

- **Input contract:** `case_findings.json` (schema_version 1.0) from a
  validator-green analyst run. The Supervisor never re-classifies cases,
  re-derives promise outcomes, or edits analyst artifacts — it reads them.
- **Owner → assignee:** the analyst's `owner_recommended` queue (from the
  map's §4 stuck-check matrix) is resolved to a concrete assignee only via
  the **approved owner mapping** in the config. `unresolved` owners escalate
  to the Journey Manager — never guessed.
- **SLA discipline:** the recovery task SLA is separate from the customer
  promise SLA and per-step deadlines. Retries and reassignments never reset
  the original customer deadline; the recovery SLA is set per task type from
  the approved config only.
- **Guardrails:** the journey map's §6 per-agent table binds. The Supervisor
  cannot call financial, issuance or provider endpoints on behalf of a Doer
  without independent authorization, and escalates before a task deadline or
  on uncertainty.

## Output contract (fixed)

Produce exactly this artifact set in `supervisor_agent/runs/<run_id>/`
(`run_id` defaults to the analyst run it supervises, suffixed `_s`):

| Artifact | File |
|---|---|
| Supervision summary (human-readable) | `supervision_summary.md` |
| Task ledger (machine-readable, primary record) | `task_ledger.json` |
| Assignment queue view | `assignment_queue.csv` |
| Recheck log (per recheck cycle) | `recheck_log.json` |
| Escalation record | `escalations.json` |
| Run manifest | `run_manifest.json` |

Formats and keys are fixed in
[reference/output-contract.md](reference/output-contract.md). The
`task_ledger.json` is the interface for the **Journey Manager** review and
the audit trail for Doer/human actions.

## Step 0 — Take the supervision input

Collect (record unsupplied items as gaps):

- Analyst run directory (`analyst_agent/runs/<run_id>/`) or an explicit
  filtered subset of findings.
- Assignment scope: all actionable cases or a named problem/class subset.
- Approved owner→assignee mapping and task-type→recovery-SLA table
  (from the activated config; otherwise absent — draft-only mode).
- Approved alert channels and recheck cadence.
- Recheck evidence sources (approved, side-effect-verified probes only).

## Step 1 — Validate the handoff

1. Run the analyst validator against the source run
   (`analyst_agent/skill/scripts/validate_outputs.py`); refuse non-green runs.
2. Check `schema_version`, `mode`, and that every finding carries
   `supervision_handoff.ready` with a non-empty `next_check`.
3. Confirm config prerequisites: owner mapping, recovery SLAs, task
   capability. Missing prerequisites → **draft-only mode** (Step 2 produces
   a plan; nothing is assigned or alerted).

## Step 2 — Build tasks from findings

**Opt-in risk checkpoint policy:** Set `handoff_policy: risk_checkpoint_v1`
in the Supervisor manifest only when the source analyst run includes the
validated optional `supervisor_handoff.json`. For this policy, create tasks
only for its eligible cases, including its immediate human-review action,
forecast basis and original deadline; ignore legacy readiness for selection.
An empty handoff produces an empty task ledger and queue. `forecast_review`
is a separate review queue, not an automatic task source. For other runs use
the legacy policy below. Preserve review of safety exceptions outside this
queue. Rechecks in the Analyst plan are proposals, never proof of scheduling.
Cross-run deduplication requires an approved stable identity and atomic task
upsert; otherwise remain draft-only rather than claim deduplication. Track a
handed-off task through resolution even if the case leaves the checkpoint.

One task per actionable finding (`supervision_handoff.ready = true`):

| Field | Source |
|---|---|
| `task_id` | `task_<case_ref prefix>_<n>` |
| `case_ref`, `journey`, `run_id` | analyst finding |
| `title` | blocked transition + promise class |
| `description` | `class_basis` + `stuck_matrix_row` + `next_check` verbatim |
| `assignee_type` | `doer_agent` \| `human_specialist` (see Step 3) |
| `assignee` | resolved via approved owner mapping, else `unassigned_pending_jm` |
| `owner_queue` | analyst `owner_recommended` |
| `recovery_sla` | task-type SLA from approved config, else `null` with `no_approved_recovery_sla` |
| `customer_deadline` | untouched original promise deadline (never reset); `null` when unapproved |
| `evidence_refs` | analyst `evidence` + `evidence_needed` |
| `prohibited_actions` | from the map §6: financial writes, issuance, callbacks, customer contact |

`breach` and `money_moved_without_recorded_capture` findings always produce
`human_specialist` tasks (financial approval and ambiguity policy).

## Step 3 — Assign

- Resolve `owner_queue` → assignee via the approved mapping. Doer Agents
  receive only specifically approved, registered, low-risk actions for the
  assigned case and workflow version (verified preconditions, scope,
  idempotency, audit logging). Ambiguity or high risk → human specialist.
- Alert the assignee through an approved channel with the task record and
  evidence; alerting without an approved channel is a recorded gap, not a
  side channel.
- In draft-only mode, emit the full assignment plan to `task_ledger.json`
  with `status: draft_unassigned` and stop.

## Step 4 — Track and recheck

- Track every open task against its recovery SLA; the **original customer
  deadline is preserved** across retries and reassignments.
- Recheck on the approved cadence using approved read probes only; record
  each recheck in `recheck_log.json` — probe used, evidence obtained,
  freshness, whether the case advanced.
- Case advanced to promise-met (either arm evidenced) → mark the task
  `resolved_progressed`, attach evidence, close.
- Assignee acknowledged and resolved → `resolved_by_assignee` with the
  Doer/human outcome reference. The Supervisor never certifies settlement
  or issuance itself; it records the assignee's evidence.
- No progress within SLA → Step 5.

## Step 5 — Reassign or escalate

- Reassign at most once per task on no-progress (new assignee of the same
  or higher queue), preserving the original customer deadline and full task
  history in the ledger.
- Escalate — before the task deadline, on uncertainty, on conflicting
  evidence, or when the analyst marked `escalation_reason` — to the next
  queue or the Journey Manager, recorded in `escalations.json` with reason
  and required decision.
- Unresolved owner + no-progress → Journey Manager, never a guessed queue.

## Step 6 — Emit and summarize

1. Cross-check the ledger: every actionable finding has exactly one task;
   every task's evidence refs resolve; prohibited actions listed per task.
2. Run the validator:
   ```
   python3 supervisor_agent/skill/scripts/validate_outputs.py \
     supervisor_agent/runs/<run_id>
   ```
   Fix and re-run until green.
3. Summarize: tasks by status/queue, SLA health, escalations, resolutions,
   and gaps — for Journey Manager review. The Supervisor stops there; Doer
   and human specialists act under their own capabilities.

## Hard rules

- **Orchestration only.** No financial writes, policy issuance/reissuance,
  payment changes, callback/provider-webhook replay, or customer
  communication — by the Supervisor directly, or "on behalf of" a Doer
  without independent authorization.
- Task management writes only within separately approved task-management
  capabilities; no approved capability → draft-only mode.
- Rechecks use approved, side-effect-verified reads. **GET ≠ read-only** —
  payment `/verify`, `/details` and proposal V2 GET are prohibited as probes.
- Retries and reassignments never reset the original customer deadline.
- No invented assignees, SLAs, or resolutions. Unapproved → null + gap.
- No credentials or raw PII in artifacts; case refs stay pseudonymous;
  per-case money amounts handled per access policy.
- Every assignment, reassignment, escalation and resolution is ledgered
  with evidence references — full audit trail, no silent state changes.
- A resolved task records the assignee's evidence; the Supervisor does not
  certify settlement (bank/PSP proof) or issuance (corroborated policy
  record) itself.

## Resources

- [reference/output-contract.md](reference/output-contract.md) — task ledger
  schema, queue CSV columns, recheck/escalation formats, manifest
- [reference/assignment-rules.md](reference/assignment-rules.md) —
  owner→assignee resolution, doer vs human routing, draft-only mode
- [templates/supervision_summary_template.md](templates/supervision_summary_template.md)
- [templates/task_template.json](templates/task_template.json)
- [templates/run_manifest_template.json](templates/run_manifest_template.json)
- [scripts/validate_outputs.py](scripts/validate_outputs.py) — artifact
  consistency validator
- Upstream: [`../../analyst_agent/skill/`](../../analyst_agent/skill/)
  (`case_findings.json` contract, owner-mapping, problem-detection)
- Guardrails source: journey map §6 per-agent table; roles: `context.md`
