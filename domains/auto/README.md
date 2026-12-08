# Auto journey evidence

OWE Engineering owns the Auto domain's mapping from authoritative source data to journey evidence.
The Vahan adapter interprets a captured response from the Auto Policy `policy-event-status` API.
Its input and output keep raw policy numbers outside the Analyst observation and Supervisor handoff.

- The case file contains `case_ref`, the exact versioned `policy_number`, and `started_at`.
- The capture file contains `response` (the Auto Policy JSON response), `observed_at` (the time the adapter read it), and optional `confirmed_at` (the authoritative Vahan read-back occurrence time).
- Status evidence requires an exact policy-version match and the published freshness window. The Auto Policy endpoint can return a sibling version for `NOT_REQUIRED`.
- At `vahan.policy_update_confirmed`, only `UPLOADED` with a valid confirmation time produces a reached milestone. `SUCCESS` keeps Vahan confirmation pending.
- A fresh `FAILURE` at `vahan.upload_prepared` or `vahan.upload_submitted` may be referred to the Supervisor for an approved one-attempt Maverick IIB re-drive. The recheck uses the read path for `vahan.policy_update_confirmed`.
- Other nodes require their own evidence. A missing, stale, or ambiguous record produces an evidence gap.

Run the normalization step from the repository root with the case and capture stored in an authorized local directory:

```sh
python3 -m domains.auto.vahan --node vahan.policy_update_confirmed \\
  --case "$case_file" --capture "$status_capture" --max-age-seconds "$policy_freshness_seconds"
```

The command reads the two files and emits a v1 decision. Its `observation` member follows the Analyst
status-adapter contract. Its `rectification` member refers a case for review. The helper sends no network
requests. Live use requires an approved case-to-policy binding and an authoritative occurrence-time source.

## BigQuery upload failure replay

Set `OWE_VAHAN_UPLOAD_TABLE` to the approved fully qualified BigQuery table and
`OWE_VAHAN_STATUS_HOST` to the approved Auto Policy hostname. For the local app, use the ignored
root `.env` file. The BigQuery identity must already have read access.

The Vahan Journey Mapper rebuild uses [the production transition query](vahan_mapping.sql) through the
registered BigQuery reader. It aggregates seven days of observed transitions between exact policy
versions and endpoints. The map stores the source table, query hash and job ID. A rebuild replaces a
saved unpublished version once the new map has a reachable `UPLOADED` node. The replacement starts
with fresh approvals. The warehouse replay is a source for mapping and review in this app. The
verification cURL reads the current IIB record from Auto Policy for an exact policy version.

Render [the read-only replay SQL](vahan_upload_failure_replay.sql) with `python3 -m domains.auto.vahan_mapping`
after exporting `OWE_VAHAN_UPLOAD_TABLE`. Run the rendered query in BigQuery in `asia-south1`.
It returns each policy number and upload endpoint whose
most recent recorded status includes `FAILURE`. A same-time status conflict appears as `AMBIGUOUS`.
The result includes the preceding recorded status, the observed failure interval and review flags for a
newer numbered policy version or an `UPLOADED` status on another endpoint. Use the suffix embedded in
`policy_number` as the policy version when present. The table's numeric `version` often differs from it.

The timestamp is the source row's status update time, with the row's creation time as a fallback. The
replay covers recorded upload states. Status history can be incomplete when source rows are updated in
place. The query sends no recovery requests.

## One-case autonomous recovery test

Run `PYTHONPATH=tests python3 -m unittest -v tests.test_vahan_autonomous_recovery` from the repository root.
The test drops one fixture submission message and runs the published fixture policy through the
Analyst, Supervisor, and Doer. It checks the action receipt, the subsequent submission event, and
the final customer-visible event. The playbook is scoped to the synthetic fixture and to one attempt.
