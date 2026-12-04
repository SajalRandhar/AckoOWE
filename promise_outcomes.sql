-- GoogleSQL, storm-wall-185017, asia-south1. Read-only aggregate replay.
-- Sample: motor-car proposals created in the two-hour window below.
-- Outcome deadlines are measured from the proposal's payment_initiated timestamp.
-- Select the final rollup or use journey_instances within an authorized environment.
WITH
  settings AS (
    SELECT
      TIMESTAMP('2026-11-27 10:00:00+05:30') AS cohort_start,
      TIMESTAMP('2026-11-27 12:00:00+05:30') AS cohort_end,
      TIMESTAMP('2026-12-04 00:00:00+05:30') AS observation_end,
      48 AS illustrative_sla_hours
  ),
  -- The proposal timeline stores these timestamps as Unix milliseconds.
  proposal_snapshots AS (
    SELECT
      id AS proposal_id,
      proposal_ekey,
      updated_on AS proposal_updated_at,
      JSON_VALUE(data, '$.status') AS current_proposal_status,
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.payment_done') AS INT64)) AS payment_done_at,
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.payment_done_policy_data_pending') AS INT64)) AS data_pending_at,
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.pi_pending') AS INT64)) AS pi_pending_at,
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.pi_scheduled') AS INT64)) AS pi_scheduled_at,
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.pi_approved') AS INT64)) AS pi_approved_at,
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.pi_rejected') AS INT64)) AS pi_rejected_at,
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.pi_cancelled') AS INT64)) AS pi_cancelled_at,
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.pi_not_scheduled_by_user') AS INT64)) AS pi_not_scheduled_at,
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.terminated') AS INT64)) AS terminated_at,
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.refund_ready') AS INT64)) AS refund_ready_at,
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.refund_issued') AS INT64)) AS refund_issued_at,
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.payment_initiated') AS INT64)) AS initiated_at,
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.policy_ready') AS INT64)) AS policy_ready_at,
      SAFE.TIMESTAMP_MILLIS(SAFE_CAST(JSON_VALUE(data, '$.timeline.policy_issued') AS INT64)) AS issued_at,
      NULLIF(JSON_VALUE(data, '$.policy.policy_number'), '') AS policy_number
    FROM `storm-wall-185017.DataMigrator.proposal_builder_auto_proposal`
    CROSS JOIN settings
    WHERE product = 'car'
      AND created_on >= cohort_start AND created_on < cohort_end
      AND NULLIF(proposal_ekey, '') IS NOT NULL
    QUALIFY ROW_NUMBER() OVER (
      PARTITION BY proposal_ekey ORDER BY updated_on DESC, update_id DESC, id DESC
    ) = 1
  ),
  initiated_proposals AS (
    SELECT *
    FROM proposal_snapshots
    CROSS JOIN settings
    WHERE initiated_at >= cohort_start AND initiated_at < observation_end
  ),
  payment_records AS (
    SELECT
      id AS payment_attempt_id,
      client_reference_id,
      status,
      amount,
      payment_on,
      created_on,
      updated_on
    FROM `storm-wall-185017.payinservice_silver.payment`
    CROSS JOIN settings
    WHERE updated_on >= cohort_start
      AND updated_on < CURRENT_TIMESTAMP()
      AND created_on >= cohort_start AND created_on < observation_end
      AND lob = 'auto' AND app IN ('android_app_native', 'ios_app_native', 'mweb', 'web')
      AND NULLIF(client_reference_id, '') IS NOT NULL
    QUALIFY ROW_NUMBER() OVER (
      PARTITION BY id ORDER BY updated_on DESC, _silver_updated_at DESC
    ) = 1
  ),
  attempt_evidence AS (
    SELECT
      proposal.proposal_ekey,
      COUNT(payment.payment_attempt_id) AS matched_attempts,
      COUNTIF(payment.updated_on <= proposal.observation_end AND payment.status = 'pending') AS pending_attempts,
      COUNTIF(payment.updated_on <= proposal.observation_end AND payment.status = 'failure') AS failed_attempts,
      MIN(IF(
        payment.status = 'success'
        AND payment.payment_on >= proposal.initiated_at
        AND payment.payment_on <= proposal.observation_end,
        payment.payment_on, NULL
      )) AS payin_success_at
    FROM initiated_proposals AS proposal
    LEFT JOIN payment_records AS payment
      ON payment.client_reference_id = proposal.proposal_ekey
    GROUP BY proposal.proposal_ekey
  ),
  policy_ledger AS (
    SELECT policy_number, MIN(created_on) AS first_policy_record_at
    FROM `storm-wall-185017.Product.ackore_policy_motor`
    CROSS JOIN settings
    WHERE created_on >= cohort_start AND created_on <= observation_end
      AND NULLIF(policy_number, '') IS NOT NULL
    GROUP BY policy_number
  ),
  journey_evidence AS (
    SELECT
      proposal.proposal_ekey,
      proposal.proposal_id,
      proposal.initiated_at,
      IF(proposal.payment_done_at BETWEEN proposal.initiated_at AND proposal.observation_end, proposal.payment_done_at, NULL) AS payment_done_at,
      IF(proposal.data_pending_at BETWEEN proposal.initiated_at AND proposal.observation_end, proposal.data_pending_at, NULL) AS data_pending_at,
      IF(proposal.pi_pending_at BETWEEN proposal.initiated_at AND proposal.observation_end, proposal.pi_pending_at, NULL) AS pi_pending_at,
      IF(proposal.pi_scheduled_at BETWEEN proposal.initiated_at AND proposal.observation_end, proposal.pi_scheduled_at, NULL) AS pi_scheduled_at,
      IF(proposal.pi_approved_at BETWEEN proposal.initiated_at AND proposal.observation_end, proposal.pi_approved_at, NULL) AS pi_approved_at,
      IF(proposal.pi_rejected_at BETWEEN proposal.initiated_at AND proposal.observation_end, proposal.pi_rejected_at, NULL) AS pi_rejected_at,
      IF(proposal.pi_cancelled_at BETWEEN proposal.initiated_at AND proposal.observation_end, proposal.pi_cancelled_at, NULL) AS pi_cancelled_at,
      IF(proposal.pi_not_scheduled_at BETWEEN proposal.initiated_at AND proposal.observation_end, proposal.pi_not_scheduled_at, NULL) AS pi_not_scheduled_at,
      IF(proposal.terminated_at BETWEEN proposal.initiated_at AND proposal.observation_end, proposal.terminated_at, NULL) AS terminated_at,
      IF(proposal.refund_ready_at BETWEEN proposal.initiated_at AND proposal.observation_end, proposal.refund_ready_at, NULL) AS refund_ready_at,
      IF(proposal.refund_issued_at BETWEEN proposal.initiated_at AND proposal.observation_end, proposal.refund_issued_at, NULL) AS refund_issued_at,
      attempt.matched_attempts,
      attempt.payin_success_at,
      attempt.pending_attempts,
      attempt.failed_attempts,
      IF(proposal.policy_ready_at BETWEEN proposal.initiated_at AND proposal.observation_end,
        proposal.policy_ready_at, NULL) AS policy_ready_at,
      IF(proposal.policy_number IS NOT NULL
        AND proposal.issued_at BETWEEN proposal.initiated_at AND proposal.observation_end,
        proposal.issued_at, NULL) AS proposal_issue_proof_at,
      ledger.first_policy_record_at AS motor_policy_corroborated_at,
      IF(proposal.proposal_updated_at <= proposal.observation_end,
        proposal.current_proposal_status, NULL) AS proposal_status_observed_by_cutoff,
      proposal.observation_end,
      TIMESTAMP_ADD(proposal.initiated_at, INTERVAL proposal.illustrative_sla_hours HOUR) AS promise_due_at
    FROM initiated_proposals AS proposal
    JOIN attempt_evidence AS attempt USING (proposal_ekey)
    LEFT JOIN policy_ledger AS ledger
      ON ledger.policy_number = proposal.policy_number
      AND ledger.first_policy_record_at >= proposal.initiated_at
  ),
  journey_instances AS (
    SELECT *,
      CASE
        WHEN matched_attempts = 0 THEN 'scope_unconfirmed_no_customer_payin'
        WHEN proposal_issue_proof_at IS NOT NULL AND motor_policy_corroborated_at IS NULL
          THEN 'issuance_signal_without_motor_policy_corroboration'
        WHEN proposal_issue_proof_at IS NOT NULL AND proposal_issue_proof_at <= promise_due_at
          THEN 's0_policy_issued_on_time'
        WHEN proposal_issue_proof_at IS NOT NULL THEN 's0_policy_issued_late'
        WHEN promise_due_at > observation_end THEN 'sla_open'
        WHEN payin_success_at IS NULL AND policy_ready_at IS NULL
          AND failed_attempts = matched_attempts THEN 'all_recorded_attempts_failed'
        WHEN payin_success_at IS NULL AND policy_ready_at IS NULL
          THEN 's1_no_payin_success_evidence_by_cutoff'
        WHEN policy_ready_at IS NOT NULL THEN 'policy_ready_no_issuance_proof_by_cutoff'
        ELSE 'payin_success_no_issuance_proof_by_cutoff'
      END AS outcome
    FROM journey_evidence
  )

-- Promise-level classification: policy issued OR (captured payment AND refund processed successfully).
,scoped_attempt_ids AS (
  SELECT j.proposal_ekey, p.payment_attempt_id
  FROM journey_instances j
  JOIN payment_records p ON p.client_reference_id = j.proposal_ekey
  WHERE j.matched_attempts > 0
),
refund_records AS (
  -- Point-in-time refund rows visible by the observation cutoff.
  SELECT id, payment_id, status, CAST(amount AS FLOAT64) AS amount, created_on, updated_on
  FROM `storm-wall-185017.payinservice_silver.refund`
  CROSS JOIN settings
  WHERE updated_on >= cohort_start AND updated_on <= observation_end
    AND created_on >= cohort_start AND created_on <= observation_end
  QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY updated_on DESC, _silver_updated_at DESC) = 1
),
refund_evidence AS (
  SELECT sa.proposal_ekey,
    COUNT(r.id) AS refund_record_count,
    COUNTIF(r.status = 'refunded') AS refunded_record_count,
    SUM(IF(r.status = 'refunded', r.amount, 0)) AS refunded_amount_total,
    MIN(r.created_on) AS first_refund_created_at,
    MAX(IF(r.status = 'refunded', r.updated_on, NULL)) AS last_refunded_updated_at,
    TO_JSON_STRING(ARRAY_AGG(DISTINCT r.status IGNORE NULLS)) AS refund_statuses
  FROM scoped_attempt_ids sa
  LEFT JOIN refund_records r ON r.payment_id = sa.payment_attempt_id
  GROUP BY sa.proposal_ekey
),
success_attempt AS (
  SELECT j.proposal_ekey, p.amount AS success_payment_amount
  FROM journey_instances j
  JOIN payment_records p ON p.client_reference_id = j.proposal_ekey
  WHERE j.payin_success_at IS NOT NULL
    AND p.status = 'success'
    AND p.payment_on >= j.initiated_at AND p.payment_on <= j.observation_end
  QUALIFY ROW_NUMBER() OVER (
    PARTITION BY j.proposal_ekey ORDER BY p.payment_on, p.created_on, p.payment_attempt_id
  ) = 1
),
promise_instances AS (
  SELECT
    j.*,
    re.refund_record_count, re.refunded_record_count, re.refund_statuses,
    re.refunded_amount_total, re.first_refund_created_at, re.last_refunded_updated_at,
    sa.success_payment_amount,
    IF(sa.success_payment_amount IS NULL, NULL,
      re.refunded_amount_total >= sa.success_payment_amount) AS full_refund_amount_coverage,
    CASE
      WHEN j.proposal_issue_proof_at IS NOT NULL AND j.motor_policy_corroborated_at IS NOT NULL
        THEN 'promise_met_policy_issued'
      WHEN j.proposal_issue_proof_at IS NOT NULL
        THEN 'issuance_signal_uncorroborated_investigate'
      WHEN j.promise_due_at > j.observation_end
        THEN 'promise_window_still_open'
      WHEN j.payin_success_at IS NULL AND re.refund_record_count > 0
        THEN 'no_recorded_capture_but_refund_evidence_review'
      WHEN j.payin_success_at IS NULL AND j.failed_attempts = j.matched_attempts
        THEN 'no_capture_all_attempts_failed_no_refund_obligation'
      WHEN j.payin_success_at IS NULL
        THEN 'no_capture_promise_open_or_abandoned_no_refund_obligation'
      WHEN re.refunded_record_count > 0
        AND (sa.success_payment_amount IS NULL OR re.refunded_amount_total >= sa.success_payment_amount)
        THEN 'promise_refund_warehouse_evidence_settlement_unverified'
      WHEN re.refunded_record_count > 0
        THEN 'refund_refunded_partial_amount_review'
      WHEN re.refund_record_count > 0
        THEN 'refund_initiated_not_successful_by_cutoff'
      WHEN j.proposal_status_observed_by_cutoff = 'refund_issued'
        THEN 'proposal_says_refund_issued_no_payin_refund_record'
      WHEN j.proposal_status_observed_by_cutoff = 'pi_scheduled'
        THEN 'open_inspection_pending_refund_not_yet_due'
      ELSE 'paid_no_issuance_no_refund_evidence'
    END AS promise_outcome
  FROM journey_instances j
  LEFT JOIN refund_evidence re USING (proposal_ekey)
  LEFT JOIN success_attempt sa USING (proposal_ekey)
  WHERE j.matched_attempts > 0
)
SELECT
  TO_HEX(SHA256(CONCAT('<fresh per-run salt - not committed>:', proposal_ekey))) AS case_hash,
  outcome AS journey_outcome,
  promise_outcome,
  proposal_status_observed_by_cutoff,
  motor_policy_corroborated_at IS NOT NULL AS policy_corroborated,
  refund_record_count,
  refunded_record_count,
  refund_statuses,
  success_payment_amount,
  refunded_amount_total,
  full_refund_amount_coverage,
  TIMESTAMP_DIFF(payin_success_at, initiated_at, SECOND) AS s1_to_payin_s,
  TIMESTAMP_DIFF(first_refund_created_at, initiated_at, SECOND) AS s1_to_first_refund_created_s,
  TIMESTAMP_DIFF(first_refund_created_at, payin_success_at, SECOND) AS payin_to_first_refund_created_s,
  TIMESTAMP_DIFF(last_refunded_updated_at, first_refund_created_at, SECOND) AS first_refund_created_to_last_refunded_updated_s,
  TIMESTAMP_DIFF(last_refunded_updated_at, initiated_at, SECOND) AS s1_to_refund_arm_completion_s,
  TIMESTAMP_DIFF(IF(motor_policy_corroborated_at IS NOT NULL, proposal_issue_proof_at, NULL), initiated_at, SECOND) AS s1_to_issue_s
FROM promise_instances
ORDER BY promise_outcome, case_hash;
