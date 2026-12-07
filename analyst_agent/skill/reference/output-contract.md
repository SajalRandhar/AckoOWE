# Journey Analyst output contract

All analysis outputs live in `analyst_agent/runs/<run_id>/` where `<run_id>`
defaults to `run_<UTC timestamp>`. The journey-map files (`journey-maps/<slug>/`
or the exemplar at the workspace root) are read-only inputs; nothing in this
contract writes to them. The reusable analyst skill itself lives in
`analyst_agent/skill/`.

## Interface version

`run_manifest.json` carries `schema_version` (current: `1.0`). Consumers
(Supervision Agent, human tooling) must check it. Additive optional fields
are backward-compatible; renaming, removing, or re-typing fields requires a
minor-version bump and a note in this file.

## 1. `case_findings.json` — primary handoff (machine-readable)

```json
{
  "schema_version": "1.0",
  "run_id": "run_2026-12-06T0930Z",
  "journey": "motor_payment_policy",
  "journey_dir": ".",
  "mode": "retrospective",
  "cohort": {
    "window_start": "2026-11-27T10:00:00+05:30",
    "window_end": "2026-11-27T12:00:00+05:30",
    "cutoff": "2026-12-04T00:00:00+05:30",
    "scope_filters": "product='car'; lob='auto'; apps in (android_app_native, ios_app_native, mweb, web)"
  },
  "config_gaps": ["refund settlement source unverified", "no approved owner mapping"],
  "findings": [ { /* one case_finding object per journey key */ } ]
}
```

### case_finding object (required keys unless marked optional)

| Key | Type | Rules |
|---|---|---|
| `case_ref` | string | Salted-SHA256 pseudonym from per-case files. Never a raw identifier. |
| `journey_key` | string | Key type name from the map (e.g. `proposal_ekey`), not the value. |
| `version_channel` | string \| null | Applicable config/version if evidenced, else null (never guessed). |
| `mode` | string | `retrospective` \| `monitoring`. |
| `promise_class` | string | One of the fixed classes (Step 4 of SKILL.md). |
| `class_basis` | string | Short rationale citing evidence. |
| `last_evidenced_state` | string \| null | State name from the map's graph. |
| `last_evidence_tier` | string | `verified` \| `observed` \| `unknown`. |
| `applicable_next_transition` | string \| null | `last -> next` from the map's graph; null when terminal or unknown. |
| `blocked_transition` | string \| null | The stuck transition when the case is actionable, else null. |
| `stuck_matrix_row` | string \| null | Quote/identifier of the map §4 row applied. |
| `deadline_status` | string | `within_deadline` \| `overdue` \| `at_risk` \| `no_approved_deadline` \| `not_applicable`. |
| `deadline_detail` | object \| null | `{arm, anchor, approved_duration_s, elapsed_s}` only from approved config; never percentiles. |
| `evidence` | array | Items: `{source_file, interval_label?, case_hash, observed_at, freshness_caveat?}`. Each `source_file` must exist in the run dir or journey dir. |
| `evidence_needed` | array | Named missing evidence (e.g. "side-effect-free inspection status probe") with why. |
| `owner_recommended` | string | Queue from the map's §4, or `unresolved`. |
| `owner_basis` | string | Why this queue (the §4 interpretation), or the config gap. |
| `next_check` | string | An approved read or review step. Never a mutating action. |
| `uncertainties` | array | Small-n, proxy timestamps, snapshot-latest semantics, negative ordering, censoring. |
| `escalation_reason` | string \| null | Set when human review is required (breach, money-moved-without-capture, conflicting evidence). |
| `confidence` | object \| null | Optional, additive. `{value: number\|null, status: "approved"\|"proposed", basis: string}`. `value` stays null until the confidence formula is approved. |
| `problem_id` | string \| null | Optional. Set when the Step 7 pass assigned this case to a named problem. |
| `supervision_handoff` | object | Fixed shape: `{ready: bool, blocked_by: string[]}`. The Analyst never assigns work; `ready: true` only means "complete finding, awaiting Supervision". |

Unknown values are `null` or `"unknown"` — never `0`, never omitted where the
key is required.

## 2. `promise_rollup.json`

```json
{
  "schema_version": "1.0",
  "run_id": "run_2026-12-06T0930Z",
  "journey": "motor_payment_policy",
  "scoped_journeys": 851,
  "classes": {
    "met_fulfilment": 590,
    "met_compensation_provisional": 11,
    "open": 3,
    "at_risk": 0,
    "breach": 0,
    "no_capture_attempts_failed": 62,
    "no_capture_open_abandoned": 184,
    "money_moved_without_recorded_capture": 1,
    "evidence_insufficient": 0
  },
  "breach_and_atrisk_retained_even_when_zero": true,
  "reconciliation": {
    "sum_matches_scoped": true,
    "comparison_to_map_promise_outcomes": "identical cohort/cutoff; counts match promise_outcomes_results.json",
    "differences": []
  },
  "config_gaps": [],
  "problems": [
    {
      "problem_id": "prob_001",
      "blocked_transition": "pi_scheduled -> pi_approved",
      "n_stuck": 3,
      "segment": {"dimension": "inspection_channel", "value": "home_visit"},
      "class": "operational",
      "coverage": 0.67,
      "baseline": 0.31,
      "lift": 2.16,
      "evidence": ["step_sla_results.json"],
      "impact": {"open_customers": 3, "value_at_risk": null, "oldest_wait_s": 261048},
      "confidence": {"value": null, "status": "proposed", "basis": "coverage/lift/n reported; formula unapproved"},
      "decision_record": "grouped; thresholds unapproved -> class unknown pending config"
    }
  ]
}
```

`problems` is **optional** and additive (schema_version unchanged): only
present when the Step 7 problem-detection pass ran. Each problem carries its
evidence references, lift inputs, a class from the fixed vocabulary
(`code_defect` | `operational` | `unknown`), and a confidence object whose
`value` is `null` with `status: "proposed"` until the Journey Manager
approves the formula. Abstained transitions do not appear as problems.

Class keys are fixed and must not be renamed. At-risk and breach classes are
present even when 0. `reconciliation.sum_matches_scoped` must be true or the
run fails validation.

## 3. `overdue_queue.csv`

Columns (fixed order):

```
case_ref,promise_class,last_evidenced_state,blocked_transition,deadline_status,owner_recommended,next_check,evidence_refs
```

One row per actionable case (Step 5 of SKILL.md). `evidence_refs` is a
semicolon-joined list of `source_file#interval_label`.

## 4. `analysis_summary.md`

Fixed sections: `## Run overview`, `## Promise rollup`,
`## Top blocked transitions`, `## Unresolved owners`, `## Evidence and
limitations`, `## Config gaps`, `## Handoff notes`. Number provenance rule
applies: every figure cites a results file; link artifacts with relative
paths.

## 5. `analysis_queries.sql` + `*_results.json`

All new queries in one file, prefixed by the journey's `journey_replay_ctes.sql`
chain (reference the journey's file; do not duplicate the CTEs). Every query's
output is saved as a matching `*_results.json`. Interval labels stay numbered
(`01 …`) so case hashes map back to aggregate rows. Cost caps and partition
filters are mandatory and documented as SQL comments.

## 6. `run_manifest.json`

```json
{
  "schema_version": "1.0",
  "run_id": "run_2026-12-06T0930Z",
  "generated_at": "2026-12-06T09:31:00Z",
  "journey": "motor_payment_policy",
  "journey_map_files_used": ["Motor_Payment_Policy_Journey.md", "motor_payment_policy_draft.json"],
  "results_files_used": ["promise_outcomes_results.json", "all_case_timings.json"],
  "outputs": ["case_findings.json", "promise_rollup.json", "overdue_queue.csv", "analysis_summary.md"],
  "mode": "retrospective",
  "salt_used": false,
  "validator": {"script": "validate_outputs.py", "status": "pass"},
  "gaps": []
}
```

`salt_used` must always be `false`: the analyst never handles the salt; case
keys come from existing per-case files or are re-hashed inside the warehouse
query with a fresh, unlogged salt.

## Compatibility notes

- Optional journey-history handoff outputs and input are defined in
  [risk-handoff.md](risk-handoff.md). They are additive, opt-in and do not
  modify the legacy `supervision_handoff` or existing promise classes.

- Class names deliberately mirror `promise_outcomes_results.json` categories
  from the mapper so per-cohort counts reconcile 1:1.
- `case_findings.json` keys align with the mapper's draft JSON vocabulary
  (promise arms, stuck-check matrix, guardrails) so a Supervision Agent can
  resolve any field back to the map.
- Downstream modules must treat `owner_recommended` as a recommendation and
  `next_check` as a review step — never as authorized actions.
