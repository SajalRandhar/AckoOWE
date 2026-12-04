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
      proposal.initiated_at,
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
SELECT
  outcome,
  COUNT(*) AS proposals,
  COUNTIF(matched_attempts > 1) AS proposals_with_multiple_payin_attempts,
  COUNTIF(payin_success_at IS NOT NULL) AS payin_success_observed,
  COUNTIF(policy_ready_at IS NOT NULL) AS policy_ready_observed,
  COUNTIF(motor_policy_corroborated_at IS NOT NULL) AS motor_policy_corroborated,
  COUNTIF(payin_success_at <= policy_ready_at AND policy_ready_at <= proposal_issue_proof_at)
    AS ordered_payin_ready_issued_evidence,
  APPROX_QUANTILES(IF(proposal_issue_proof_at IS NOT NULL,
    TIMESTAMP_DIFF(proposal_issue_proof_at, initiated_at, SECOND), NULL), 100)[SAFE_OFFSET(50)]
    AS issued_p50_seconds,
  APPROX_QUANTILES(IF(proposal_issue_proof_at IS NOT NULL,
    TIMESTAMP_DIFF(proposal_issue_proof_at, initiated_at, SECOND), NULL), 100)[SAFE_OFFSET(90)]
    AS issued_p90_seconds
FROM journey_instances
GROUP BY outcome
ORDER BY outcome;

