# SQL patterns (GoogleSQL / BigQuery)

All queries are **read-only SELECTs**. Adapt names to the journey; keep the structure so the validator's invariants hold. `{{LIKE_THIS}}` are placeholders. Store runnable SQL in the artifact files listed in the output contract, not in chat only.

## Cost and safety guards

- Always: `--location={{location}} --use_legacy_sql=false --maximum_bytes_billed={{cap}}`.
- Filter every large table by its partition column within the cohort window; project only needed columns; never `SELECT *`; never project raw identifiers, phone/email or free-text PII.
- If a query exceeds the billing cap, stop and note it as an access/cost limitation — do not blindly raise the cap.

## Shared CTE prefix — `journey_replay_ctes.sql`

```sql
WITH
  settings AS (
    SELECT
      TIMESTAMP('{{cohort_start_tz}}') AS cohort_start,
      TIMESTAMP('{{cohort_end_tz}}') AS cohort_end,
      TIMESTAMP('{{observation_end_tz}}') AS observation_end,
      {{illustrative_sla_hours}} AS illustrative_sla_hours
  ),
  -- Primary journey snapshot: latest row per journey key within the cohort window.
  journey_snapshots AS (
    SELECT
      id AS journey_id,
      {{journey_key}},
      updated_on AS journey_updated_at,
      JSON_VALUE(data, '$.status') AS current_status,
      -- Timeline entries are Unix milliseconds; add one SAFE.TIMESTAMP_MILLIS per state,
      -- including S1 and every intermediate/branch state observed in configs or data.
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.{{s1}}') AS INT64)) AS initiated_at,
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.{{state_a}}') AS INT64)) AS state_a_at,
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.{{terminal}}') AS INT64)) AS issued_at,
      NULLIF(JSON_VALUE(data, '$.{{corroboration_field}}'), '') AS corroboration_value
    FROM `{{project}}.{{dataset}}.{{primary_table}}`
    CROSS JOIN settings
    WHERE {{product_filter}}          -- e.g. product = 'car'
      AND created_on >= cohort_start AND created_on < cohort_end
      AND NULLIF({{journey_key}}, '') IS NOT NULL
    QUALIFY ROW_NUMBER() OVER (
      PARTITION BY {{journey_key}} ORDER BY updated_on DESC, {{tiebreakers}} DESC
    ) = 1
  ),
  initiated_journeys AS (
    SELECT * FROM journey_snapshots, settings
    WHERE initiated_at >= cohort_start AND initiated_at < observation_end
  ),
  -- Attempt/fact records: latest warehouse version per attempt id.
  fact_records AS (
    SELECT id AS attempt_id, {{journey_key_join_col}}, status,
      {{success_timestamp_col}}, amount, created_on, updated_on
    FROM `{{project}}.{{dataset}}.{{fact_table}}`
    CROSS JOIN settings
    WHERE updated_on >= cohort_start AND updated_on < CURRENT_TIMESTAMP()
      AND created_on >= cohort_start AND created_on < observation_end
      AND {{scope_filters}}           -- e.g. lob/app channel filters
      AND NULLIF({{journey_key_join_col}}, '') IS NOT NULL
    QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY updated_on DESC, _silver_updated_at DESC) = 1
  ),
  attempt_evidence AS (
    SELECT j.{{journey_key}},
      COUNT(f.attempt_id) AS matched_attempts,
      COUNTIF(f.updated_on <= j.observation_end AND f.status = '{{pending}}') AS pending_attempts,
      COUNTIF(f.updated_on <= j.observation_end AND f.status = '{{failure}}') AS failed_attempts,
      MIN(IF(f.status = '{{success}}'
        AND f.{{success_timestamp_col}} >= j.initiated_at
        AND f.{{success_timestamp_col}} <= j.observation_end,
        f.{{success_timestamp_col}}, NULL)) AS success_at
    FROM initiated_journeys j
    LEFT JOIN fact_records f ON f.{{journey_key_join_col}} = j.{{journey_key}}
    GROUP BY j.{{journey_key}}
  ),
  -- Independent corroboration ledger for the fulfilment terminal (e.g. policy number).
  terminal_ledger AS (
    SELECT {{corroboration_value}} , MIN(created_on) AS first_record_at
    FROM `{{project}}.{{dataset}}.{{ledger_table}}`
    CROSS JOIN settings
    WHERE created_on >= cohort_start AND created_on <= observation_end
      AND NULLIF({{corroboration_value}}, '') IS NOT NULL
    GROUP BY {{corroboration_value}}
  ),
  journey_evidence AS (
    SELECT
      j.{{journey_key}}, j.journey_id, j.initiated_at,
      -- Cutoff guard on every timeline entry: only timestamps inside the journey window count.
      IF(j.state_a_at BETWEEN j.initiated_at AND j.observation_end, j.state_a_at, NULL) AS state_a_at,
      /* …repeat for every state… */
      a.matched_attempts, a.success_at, a.pending_attempts, a.failed_attempts,
      IF(j.{{terminal}}_at BETWEEN j.initiated_at AND j.observation_end, j.{{terminal}}_at, NULL) AS terminal_proof_at,
      l.first_record_at AS terminal_corroborated_at,
      IF(j.journey_updated_at <= j.observation_end, j.current_status, NULL) AS status_observed_by_cutoff,
      j.observation_end,
      TIMESTAMP_ADD(j.initiated_at, INTERVAL j.illustrative_sla_hours HOUR) AS promise_due_at
    FROM initiated_journeys j
    JOIN attempt_evidence a USING ({{journey_key}})
    LEFT JOIN terminal_ledger l
      ON l.{{corroboration_value}} = j.corroboration_value
      AND l.first_record_at >= j.initiated_at
  ),
  journey_instances AS (
    SELECT *,
      CASE
        WHEN matched_attempts = 0 THEN 'scope_unconfirmed'
        WHEN terminal_proof_at IS NOT NULL AND terminal_corroborated_at IS NULL
          THEN 'terminal_signal_without_corroboration'
        WHEN terminal_proof_at IS NOT NULL AND terminal_proof_at <= promise_due_at THEN 'met_on_time'
        WHEN terminal_proof_at IS NOT NULL THEN 'met_late'
        WHEN promise_due_at > observation_end THEN 'sla_open'
        WHEN success_at IS NULL AND failed_attempts = matched_attempts THEN 'all_attempts_failed'
        WHEN success_at IS NULL THEN 'no_success_evidence'
        WHEN {{ready_state}}_at IS NOT NULL THEN 'ready_no_terminal_proof'
        ELSE 'success_no_terminal_proof'
      END AS outcome
    FROM journey_evidence
  )
```

Rollup over `outcome` goes to `replay_original.sql` (counts plus ordered-evidence flags and p50/p90 of end-to-end issuance).

## Interval percentiles — `step_sla_analysis.sql`

Append to the prefix. One numbered label per transition pair, including cross-arm intervals; numbering must match per-case `negative_order_interval_ids`:

```sql
SELECT label, COUNT(*) AS starting_cases, COUNTIF(end_at IS NULL) AS missing_end,
  COUNTIF(end_at < start_at) AS negative_order, COUNTIF(end_at >= start_at) AS valid_duration,
  APPROX_QUANTILES(IF(end_at >= start_at, TIMESTAMP_DIFF(end_at, start_at, SECOND), NULL), 100)[SAFE_OFFSET(50)]  AS p50_s,
  APPROX_QUANTILES(...same expression...)[SAFE_OFFSET(80)]  AS p80_s,
  APPROX_QUANTILES(...)[SAFE_OFFSET(90)]  AS p90_s,
  APPROX_QUANTILES(...)[SAFE_OFFSET(95)]  AS p95_s,
  APPROX_QUANTILES(...)[SAFE_OFFSET(99)]  AS p99_s
FROM journey_instances, UNNEST([
  STRUCT('01 S1 to success' AS label, initiated_at AS start_at, success_at AS end_at),
  STRUCT('02 success to {{state_a}}', success_at, state_a_at),
  /* …number every measured transition, all branches, and S1 → each promise-met end… */
  STRUCT('NN S1 to compensation arm end', initiated_at, compensation_end_at)
]) WHERE matched_attempts > 0 AND start_at IS NOT NULL
GROUP BY label ORDER BY label;
```

Rules: include attempt-level rows only when measured on the **same** attempt (e.g. earliest successful attempt creation → its success), never mixing attempts; every measured pair needs a row so edges can cite it.

## Per-case timings — `all_case_timings.sql`

Append to the prefix; one row per scoped journey:

```sql
SELECT TO_HEX(SHA256(CONCAT('{{salt}}:', {{journey_key}}))) AS case_hash,
  outcome, status_observed_by_cutoff, matched_attempts,
  TIMESTAMP_DIFF(success_at, initiated_at, SECOND) AS s1_to_success_s,
  /* one TIMESTAMP_DIFF column per interval label, named <start>_to_<end>_s */
  ARRAY(SELECT label FROM UNNEST([
    STRUCT('01' AS label, initiated_at AS start_at, success_at AS end_at),
    /* …same pairs as step_sla_analysis.sql, numbers only as labels… */
  ]) WHERE end_at < start_at) AS negative_order_interval_ids,
  TIMESTAMP_DIFF(observation_end, initiated_at, SECOND) AS observed_age_s
FROM journey_instances WHERE matched_attempts > 0 ORDER BY outcome, case_hash;
```

## Promise classification — `promise_outcomes.sql`

Append to the prefix; join the compensation-arm evidence table by attempt id with point-in-time cutoff, amount coverage, and explicit at-risk classes:

```sql
,scoped_attempt_ids AS (
  SELECT j.{{journey_key}}, f.attempt_id
  FROM journey_instances j JOIN fact_records f
    ON f.{{journey_key_join_col}} = j.{{journey_key}}
  WHERE j.matched_attempts > 0
),
compensation_records AS (        -- e.g. refunds; keep point-in-time versions by cutoff
  SELECT id, attempt_join_id, status, CAST(amount AS FLOAT64) AS amount, created_on, updated_on
  FROM `{{project}}.{{dataset}}.{{compensation_table}}`
  CROSS JOIN settings
  WHERE updated_on >= cohort_start AND updated_on <= observation_end
    AND created_on >= cohort_start AND created_on <= observation_end
  QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY updated_on DESC, _silver_updated_at DESC) = 1
),
compensation_evidence AS (
  SELECT s.{{journey_key}},
    COUNT(c.id) AS comp_record_count,
    COUNTIF(c.status = '{{comp_success}}') AS comp_success_count,
    SUM(IF(c.status = '{{comp_success}}', c.amount, 0)) AS comp_amount_total,
    MIN(c.created_on) AS first_comp_created_at,
    MAX(IF(c.status = '{{comp_success}}', c.updated_on, NULL)) AS last_comp_success_at,
    TO_JSON_STRING(ARRAY_AGG(DISTINCT c.status IGNORE NULLS)) AS comp_statuses
  FROM scoped_attempt_ids s
  LEFT JOIN compensation_records c ON c.{{attempt_join_id}} = s.attempt_id
  GROUP BY s.{{journey_key}}
),
success_attempt AS (
  SELECT j.{{journey_key}}, f.amount AS success_amount
  FROM journey_instances j JOIN fact_records f ON f.{{journey_key_join_col}} = j.{{journey_key}}
  WHERE j.success_at IS NOT NULL AND f.status = '{{success}}'
    AND f.{{success_timestamp_col}} >= j.initiated_at AND f.{{success_timestamp_col}} <= j.observation_end
  QUALIFY ROW_NUMBER() OVER (PARTITION BY j.{{journey_key}}
    ORDER BY f.{{success_timestamp_col}}, f.created_on, f.attempt_id) = 1
),
promise_instances AS (
  SELECT j.*, c.*, s.success_amount,
    IF(s.success_amount IS NULL, NULL, c.comp_amount_total >= s.success_amount) AS full_amount_coverage,
    CASE
      WHEN j.terminal_proof_at IS NOT NULL AND j.terminal_corroborated_at IS NOT NULL
        THEN 'promise_met_{{fulfilment}}'
      WHEN j.terminal_proof_at IS NOT NULL THEN 'terminal_signal_uncorroborated_investigate'
      WHEN j.promise_due_at > j.observation_end THEN 'promise_window_still_open'
      WHEN j.success_at IS NULL AND c.comp_record_count > 0
        THEN 'no_recorded_capture_but_compensation_evidence_review'
      WHEN j.success_at IS NULL AND j.failed_attempts = j.matched_attempts
        THEN 'no_capture_all_attempts_failed_no_obligation'
      WHEN j.success_at IS NULL THEN 'no_capture_open_or_abandoned_no_obligation'
      WHEN c.comp_success_count > 0 AND (s.success_amount IS NULL OR c.comp_amount_total >= s.success_amount)
        THEN 'promise_compensation_warehouse_evidence_settlement_unverified'
      WHEN c.comp_success_count > 0 THEN 'compensation_partial_amount_review'
      WHEN c.comp_record_count > 0 THEN 'compensation_initiated_not_successful_by_cutoff'
      WHEN j.status_observed_by_cutoff = '{{comp_status_in_primary}}'
        THEN 'primary_says_compensated_no_record'
      WHEN j.status_observed_by_cutoff = '{{open_branch_status}}' THEN 'open_{{open_branch}}_not_yet_due'
      ELSE 'value_captured_no_fulfilment_no_compensation_evidence'
    END AS promise_outcome
  FROM journey_instances j
  LEFT JOIN compensation_evidence c USING ({{journey_key}})
  LEFT JOIN success_attempt s USING ({{journey_key}})
  WHERE j.matched_attempts > 0
)
SELECT TO_HEX(SHA256(CONCAT('{{salt}}:', {{journey_key}}))) AS case_hash,
  outcome AS journey_outcome, promise_outcome, status_observed_by_cutoff,
  terminal_corroborated_at IS NOT NULL AS terminal_corroborated,
  comp_record_count, comp_success_count, comp_statuses,
  success_amount, comp_amount_total, full_amount_coverage,
  TIMESTAMP_DIFF(success_at, initiated_at, SECOND) AS s1_to_success_s,
  TIMESTAMP_DIFF(first_comp_created_at, initiated_at, SECOND) AS s1_to_first_comp_created_s,
  TIMESTAMP_DIFF(first_comp_created_at, success_at, SECOND) AS success_to_first_comp_created_s,
  TIMESTAMP_DIFF(last_comp_success_at, first_comp_created_at, SECOND) AS comp_created_to_success_s,
  TIMESTAMP_DIFF(last_comp_success_at, initiated_at, SECOND) AS s1_to_comp_arm_completion_s
FROM promise_instances ORDER BY promise_outcome, case_hash;
```

Aggregate the per-case rows **locally** (exact percentiles for small n; `n` always reported) into `promise_outcomes_results.json`: the `promise_outcomes` counter plus compensation-arm interval quantiles and the settlement-unverified note.

## Compensation record age — `<arm>_record_age.sql`

Record-level `created_on → updated_on` quantiles by status, joined to scoped attempts (as in `compensation_records` above). Label as a record-update proxy, not settlement.
