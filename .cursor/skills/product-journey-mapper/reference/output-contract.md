# Output contract

The format is identical for every journey; only names and journey-specific content vary. The exemplar is the motor mapping at this workspace root.

## Naming

- Mapping document: `<Domain>_<Journey>_Journey.md`, PascalCase words joined by underscores (exemplar: `Motor_Payment_Policy_Journey.md`).
- Draft: the document's words minus the literal `_Journey` suffix, lowercased, + `_draft.json` (exemplar: `Motor_Payment_Policy_Journey.md` → `motor_payment_policy_draft.json`). The validator derives and requires exactly this pairing.
- Support files keep **fixed names** (see SKILL.md output table) so tooling and the validator work unchanged.
- Default output directory: `journey-maps/<journey-slug>/`; the user may override.

## Mapping document — required structure

Title, then the status banner: review draft, discovery date, scope (project, location, product), "one workflow within …" limiter, link to the draft scaffold, and the code-vs-deployment caveat sentence.

1. **Workflow and branches** — mermaid flowchart (every state/branch, dashed breach edge, two promise-met terminal nodes carrying S1 end-to-end timings), edge labels with timings, the **customer promise (disjunctive)** paragraph, evidence-and-limits paragraph, edge-timing explanation and the p50/p95-vs-mean rationale.
2. **GBQ discovery, lineage and table shortlist** — total name-search count with the "not a source list" caveat, scoped candidate count, core/support table with columns *Role | BigQuery object | Upstream and code evidence | Selection / operational link*, shortlist rule paragraph, any access-limitation record (verbatim permission errors), warehouse freshness note.
3. **Event/API inventory and handoffs** — one row per step/trigger with columns *Step/trigger | Read or write and code evidence | Output → next step*, all claims pinned to commits; a `GET` is not necessarily read-only.
4. **Status checks when a journey is stuck** — preamble (decision/check, not binding; unknown stays unknown) and one row per state/branch plus breach and money-moved rows: *Last state/evidence | Verify … | Stuck or exceptional interpretation / suggested owner*.
5. **Individual journey and SLA analysis** — files list, cohort + scope + counts with BigQuery job links, notation paragraph (start/end symbols, disjunctive deadline, seconds-not-SLAs), interval table (Start present | Valid ordered | End absent | Negative | p50 | p80 | p90 | p95 | p99), interpretation and limits, promise-level outcomes table, compensation-arm timings table, suggested review thresholds (explicitly not commitments), sample outcome counts, representative pseudonymous examples table.
6. **Guardrails for downstream agents** — default-deny statement, per-agent table (*Agent | Permitted after authorization | Prohibited by default / escalation*), sensitive/state-changing operations table, non-executable cURL placeholders, enforcement-needed paragraph.
7. **Activation gates and remaining work** — numbered gates covering physical lineage, deployed-module proof, handoff/idempotency, settlement evidence, branch-specific SLA measurement, and single Journey Manager approval with `activate=false` until then.

## Draft JSON — required keys

```json
{
  "id": "<journey-slug>",
  "version": "<discovery-draft-YYYY-MM-DD-…>",
  "activate": false,
  "approval": null,
  "scope": { "project": "...", "location": "...", "product": "...", "journey_key": "...", "attempt_key": "..." },
  "warehouse_bindings": { "<role>": "<project.dataset.table>" },
  "production_bindings": { "<binding>": null },
  "promise": {
    "definition": "...", "{{fulfilment}}_arm": "...", "{{compensation}}_arm": "...",
    "closure_requires_settlement_evidence": true,
    "no_recorded_capture_caveat": "...", "breach_condition": "...",
    "monitoring_classes_zero_in_sample": ["..."],
    "statistics_file": "...", "per_case_file": "..."
  },
  "states": [ { "id": "...", "kind": "...", "evidence": "...", "owner_recommendation": "..." } ],
  "correlation": [ { "from": "...", "to": "...", "status": "..." } ],
  "sla": {
    "customer_sla_seconds": null, "step_deadlines": null, "recovery_task_sla_seconds": null,
    "status": "not_approved", "percentiles": [50, 80, 90, 95, 99],
    "statistics_file": "...", "per_case_file": "...",
    "workflow_edge_statistic": "...", "end_to_end": { "<arm>": { "p50": null, "p95": null, "n": null } }
  },
  "safety": { "execute_write_operations": false, "...": true },
  "guardrails": { "enforcement_status": "proposed_not_deployed", "default_policy": "...", "dangerous_gets": [], "restricted_operations": [], "policy_details": "..." }
}
```

Rules: `activate` must be `false` and `approval` `null` until Journey Manager approval; every `production_bindings` value stays `null` until physically verified; the `promise` object names each arm with a key ending `_arm` (exemplar: `issuance_arm`, `refund_arm`) and must carry `closure_requires_settlement_evidence: true` plus a non-empty `monitoring_classes_zero_in_sample`; state `kind` vocabulary: `start`, `intermediate`, `attempt_exception`, `conditional`, `conditional_exception`, `promise_risk`, `fulfilled`, `fulfilled_via_compensation`, `compensation_initiated_in_primary`, `exception`, with arm-specific aliases `fulfilled_via_<arm>` and `<arm>_initiated_in_<primary>` allowed (exemplar: `fulfilled_via_refund`, `refund_initiated_in_proposal`); correlation `status` must state validation level (e.g. `validated_for_sample_not_universal`, `validated_for_sample`, `source_code_mapper_candidate_deployment_unverified`); neither the document nor the draft may contain unfilled `{{...}}` template tokens (mermaid nodes use `["..."]` rectangles, never `{{...}}` hexagons); every `<section>.<key>_file` value in the draft must exist in the output directory. `scripts/validate_outputs.py` enforces all of this mechanically — run it until green.

## Support file formats

- `candidate_tables.json`: array of `{table_schema, table_name, table_type}`.
- `candidate_classification.csv`: header `bigquery_table,table_type,classification,reason,next_check`; one row per candidate; classifications exactly: `core_replay`, `support_candidate`, `lineage_upstream`, `telemetry_not_core`, `derived_candidate`, `unresolved_candidate`.
- `step_sla_results.json`: array of `{label, starting_cases, valid_duration, missing_end, negative_order, p50_s, p80_s, p90_s, p95_s, p99_s}` (string numbers allowed, as returned by BigQuery). `valid + missing_end + negative_order == starting_cases` for every row; percentiles null iff `valid_duration == 0`; monotonic p50 ≤ p80 ≤ p90 ≤ p95 ≤ p99.
- `all_case_timings.json` / `promise_case_classification.json`: one row per scoped journey, same `case_hash` set in both; values may be null (unknown); `negative_order_interval_ids` holds the numeric prefixes of aggregate labels whose full-precision pair is out of order.
- `promise_outcomes_results.json`: `promise_outcomes` map matching the per-case `promise_outcome` counter exactly, plus compensation-arm interval aggregates with `n` and a note that settlement is unverified.
- `<arm>_record_age.sql` + `<arm>_record_age_results.json`: record-level created→updated quantiles for the compensation-arm evidence table, labeled as a record-update proxy, not settlement.
- `<layer>_layer.sql` + `<layer>_layer_results.json` (optional, one pair per measured middle layer between capture and fulfilment — e.g. underwriting/eligibility dims, medical evaluation, verification/KYC): executed statements on the shared `journey_replay_ctes.sql` chain plus aggregates and per-journey rows under the same privacy rules. Any graph edge whose evidence lives here must be **count-labelled** (no percentile claims unless the figures were added to the core results files first). The document must reference every `*_results.json` present in the output directory — the validator fails orphan evidence files.
- `sample_cases.sql` + `sample_cases.json` (optional): representative pseudonymous case excerpts backing the §5 examples table.

## Handoff after Journey Studio approval

The [Analyst monitoring contract](../../../../analyst_agent/monitor/README.md#mapper--analyst)
defines the published policy projection with node and escalation spans, P50
recommendations, approved overrides, risk windows, next deadlines, actionable
owners, and Node API references. The reviewer approves the version before
publication. Recovery operations are delivered directly to Supervisor/Doer.

For automatic case discovery include `start_node_api` in the approved export.
It identifies the paginated S1 listing described in the monitoring contract.
Supply each destination's verified `node_info[].node_api` for initial and repeated state checks.
