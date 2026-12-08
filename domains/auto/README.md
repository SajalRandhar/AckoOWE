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

## GBQ Vahan upload attempts

[`vahan_attempts.py`](vahan_attempts.py) with [`vahan_attempts.sql`](vahan_attempts.sql) is a read-only Google BigQuery
(GBQ) feature. It answers: for each issued car or bike policy, which Vahan upload attempts happened on or after the
issue date, and what is the policy's status? Every result carries its source attribution (`source_type: gbq`,
project, tables, query hash and BigQuery job ID).

1. Issuance: one row per trimmed `policy_number` in `Structured.MotorAll1` with `vehicle_type` car or bike and a populated `issue_date`.
2. Attempts: `DataMigrator.acko_autopolicy_uploadstatus`, deduplicated by trimmed `policy_number` + `id` (the attempt id). The earliest `created_on` is the attempt time; the status comes from the most recently updated row.
3. The attempts are left-joined to issuance, and `DATE(attempt_created_on, 'Asia/Kolkata') >= issue_date` is applied inside the join, so policies with no qualifying attempt stay in the output. Same-day attempts qualify.
4. `attempts` mode returns every qualifying attempt with `days_since_issuance`. `policy` mode returns one status per policy (latest `last_updated_on`, falling back to `created_on`), or `NO_QUALIFYING_VAHAN_RECORD`. `summary` mode returns policies per status and the median days.

`SCHEDULED` is a status with no evidence that an upload ran; every row carries `scheduled_without_upload_evidence`.
All status values are kept.

```sh
ISSUED_FROM=2026-12-01 ISSUED_TO=2026-12-01 python3 -m domains.auto.vahan_attempts policy   # prints the SQL
```

At runtime the Journey Mapping skill calls the `warehouse.vahan_attempts` tool when its input has `vahan_attempts`,
beside its Git and event scans. Results hold a masked `policy_ref`, never the policy number. Validated on 8 Dec 2026
against production metadata: `MotorAll1` has no duplicate or conflicting policy numbers, and about 99.8% of
upload-status policies match issuance. The table has no column named for a Vahan attempt; `id` maps to exactly one
policy and repeats across status updates, so it is treated as the attempt id. Confirm that with the table owner.

## Vahan IIB recovery demo (Analyst → Supervisor → Doer, 5 policies at most)

[`vahan_recovery.py`](vahan_recovery.py) runs the recovery end to end with the controls in code: the Analyst takes only
fresh `FAILURE` policies (last 7 days, no newer version, not `UPLOADED` elsewhere); the Supervisor assigns at most
**5** (`MAX_POLICIES`) and digests the batch; a person approves that exact digest; the Doer reads the status (must be
`FAILURE`), sends one recovery request, and re-reads. A request is a receipt; only a later `SUCCESS` or `UPLOADED` counts as
verified. A policy is never sent twice (ledger written before the request). Outputs hold masked `policy_ref`s only; the
real numbers stay in `.owe/vahan_recovery/<run>/tasks.private.json` (mode 600, gitignored).

```sh
python3 -m domains.auto.vahan_recovery simulate        # synthetic policies + local stand-in services; nothing production
python3 -m domains.auto.vahan_recovery plan            # Analyst + Supervisor from BigQuery; sends nothing, prints the digest
OWE_VAHAN_RECOVERY_LIVE=1 OWE_VAHAN_STATUS_HOST=<auto-policy host> \
  python3 -m domains.auto.vahan_recovery execute --run <RUN_ID> --approve <DIGEST> --by "<your name>"
```

Live mode is off unless `OWE_VAHAN_RECOVERY_LIVE=1`, and only the Auto Policy host and `maverick-prod.live.acko.com` can be
called. Request header `X-SOURCE-ID` defaults to the runbook value `agent-postman` (`OWE_VAHAN_SOURCE_ID` overrides). The live
response schema is unverified; the status reader accepts the `iib_status` shape already used by the Analyst adapter.
