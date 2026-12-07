# Supervision output contract

All supervision outputs live in `supervisor_agent/runs/<run_id>/`. The
`run_id` convention is the supervised analyst run id suffixed `_s` (e.g.
analyst `run_2026-12-06T0936Z` → supervision `run_2026-12-06T0936Z_s`).
Analyst artifacts are read-only inputs; nothing here writes to them. The
reusable skill lives in `supervisor_agent/skill/`.

## Interface version

`run_manifest.json` carries `schema_version` (current: `1.0`). Consumers
(Journey Manager tooling, audit) must check it. Additive optional fields are
backward-compatible; renames/removals require a version bump noted here.

## 1. `task_ledger.json` — primary record (machine-readable)

```json
{
  "schema_version": "1.0",
  "run_id": "run_2026-12-06T0936Z_s",
  "source_analyst_run": "run_2026-12-06T0936Z",
  "journey": "motor_payment_policy",
  "mode": "draft_only",
  "config_gaps": ["no approved owner->assignee mapping", "no approved recovery SLAs"],
  "tasks": [ { /* one task object per actionable finding */ } ]
}
```

`mode`: `active` (approved capabilities present — tasks actually assigned
and alerted) or `draft_only` (plan emitted; nothing assigned). A run is
`draft_only` whenever any required capability or config approval is missing.

### task object

| Key | Type | Rules |
|---|---|---|
| `task_id` | string | `task_<case_ref prefix>_<n>`, unique. |
| `case_ref` | string | 64-hex pseudonym from the analyst finding. |
| `journey` | string | Journey slug. |
| `source_run` | string | Analyst run id. |
| `status` | string | `draft_unassigned` \| `assigned` \| `in_progress` \| `reassigned` \| `resolved_progressed` \| `resolved_by_assignee` \| `escalated` \| `closed_jm`. |
| `title` | string | Blocked transition + promise class. |
| `description` | string | Analyst `class_basis` + `stuck_matrix_row` + `next_check` verbatim — never paraphrased into weaker wording. |
| `assignee_type` | string | `doer_agent` \| `human_specialist` \| null (draft). |
| `assignee` | string \| null | Concrete assignee from the approved mapping, else `unassigned_pending_jm` / null. |
| `owner_queue` | string | Analyst `owner_recommended` verbatim (may be `unresolved`). |
| `recovery_sla` | object \| null | `{duration_s, source}` from approved config only; null with `no_approved_recovery_sla` otherwise. |
| `customer_deadline` | object \| null | The untouched original promise deadline; never reset by retries. Null when unapproved. |
| `evidence_refs` | array | Analyst evidence + evidence_needed; every ref must resolve (run dir, analyst run dir, or journey dir). |
| `prohibited_actions` | array | From journey map §6; at minimum financial writes, issuance, callback/webhook replay, customer communication. |
| `assignment_history` | array | Ordered `{at, from, to, reason}` — every assignment/reassignment, append-only. |
| `resolution` | object \| null | `{type, at, by, evidence_refs, note}` — evidence the assignee produced; the Supervisor does not certify settlement/issuance itself. |
| `escalation_ref` | string \| null | `escalations.json` entry id when escalated. |

## 2. `assignment_queue.csv`

Columns (fixed order):

```
task_id,case_ref,status,assignee_type,assignee,owner_queue,recovery_sla_s,customer_deadline,escalated
```

One row per task. `escalated` is `true|false`.

## 3. `recheck_log.json`

```json
{
  "schema_version": "1.0",
  "run_id": "run_2026-12-06T0936Z_s",
  "rechecks": [
    {
      "task_id": "task_0046a160_1",
      "at": "2026-12-07T10:00:00+05:30",
      "probe": "<approved probe identifier or 'none_available'>",
      "evidence_refs": ["<resolving paths>"],
      "finding": "advanced | no_progress | evidence_insufficient",
      "note": "<what changed, freshness caveats>"
    }
  ]
}
```

Probes must be approved and side-effect-verified; prohibited GETs (payment
`/verify`, `/details`, proposal V2) must never appear. Rechecks without an
approved probe record `"probe": "none_available"` and stay observational.

## 4. `escalations.json`

```json
{
  "schema_version": "1.0",
  "run_id": "run_2026-12-06T0936Z_s",
  "escalations": [
    {
      "escalation_id": "esc_001",
      "task_id": "task_0743d172_1",
      "at": "2026-12-07T10:05:00+05:30",
      "to": "journey_manager | human_specialist | <higher queue>",
      "reason": "task_deadline_approaching | uncertainty | conflicting_evidence | unresolved_owner | analyst_escalation_reason",
      "required_decision": "<what the escalatee must decide>",
      "evidence_refs": ["<resolving paths>"]
    }
  ]
}
```

Every escalation cites the task, the reason vocabulary above, and evidence.

## 5. `supervision_summary.md`

Fixed sections: `## Run overview`, `## Task status`, `## SLA health`,
`## Rechecks and resolutions`, `## Escalations`, `## Config gaps`,
`## Handoff notes`. Every figure cites the ledger/escalation files; artifact
links resolve relatively.

## 6. `run_manifest.json`

```json
{
  "schema_version": "1.0",
  "run_id": "run_2026-12-06T0936Z_s",
  "generated_at": "<ISO 8601 UTC>",
  "journey": "motor_payment_policy",
  "source_analyst_run": "run_2026-12-06T0936Z",
  "mode": "draft_only",
  "outputs": ["task_ledger.json", "assignment_queue.csv", "recheck_log.json", "escalations.json", "supervision_summary.md"],
  "validator": {"script": "validate_outputs.py", "status": "pass"},
  "gaps": []
}
```

## Compatibility notes

- Optional `run_manifest.json` field `handoff_policy` is `legacy` (default)
  or `risk_checkpoint_v1`. The latter requires a validator-green Analyst risk
  handoff and allows zero tasks. Its ledger contains exactly the handoff cases;
  forecast review entries do not automatically become tasks. This remains an
  additive opt-in contract; existing runs keep legacy behavior.

- Task fields map 1:1 to analyst finding fields (`case_ref`, `owner_queue`,
  `evidence_refs`, `next_check`); nothing is re-classified or re-computed.
- The Analyst's optional `confidence`/`problem_id` fields, when present, may
  be copied onto tasks as optional fields (additive, no schema bump).
- Downstream consumers must treat `recovery_sla` and `customer_deadline` as
  null-when-unapproved — the supervisor never substitutes illustrative
  values (e.g. the 48h example or analyst percentiles).
