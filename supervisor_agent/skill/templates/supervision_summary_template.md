# Supervision summary: <journey> — <run_id>

Status: supervision orchestration record; tasks are assignments and plans,
not executed recovery actions.

## Run overview

- Journey: <name>
- Source analyst run: `<run_id>` (validator: pass)
- Mode: <active | draft_only> — <one-line reason>
- Tasks: <n> (actionable findings supervised)

## Task status

<Table from `task_ledger.json`: status → count. Every actionable finding has
exactly one task.>

## SLA health

<Tasks within/breaching recovery SLA; customer deadlines preserved
untouched; `no_approved_recovery_sla` count.>

## Rechecks and resolutions

<From `recheck_log.json`: recheck cycles, advanced/no-progress counts;
resolutions with the assignee's evidence — settlement and issuance certified
by the evidence source, not by this agent.>

## Escalations

<From `escalations.json`: id, task, to, reason, required decision.>

## Config gaps

<Verbatim: unapproved owner mapping, recovery SLAs, alert channels, recheck
probes/cadence; anything forcing draft-only mode.>

## Handoff notes

- Primary record: [task_ledger.json](task_ledger.json) (schema_version <v>)
  for Journey Manager review and audit.
- Queue: [assignment_queue.csv](assignment_queue.csv); escalations:
  [escalations.json](escalations.json); rechecks:
  [recheck_log.json](recheck_log.json).
- Doer Agents and human specialists act under their own separately approved
  capabilities; this agent orchestrates and tracks only.
