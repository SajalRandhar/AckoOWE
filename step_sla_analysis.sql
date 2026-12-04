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
  ),
  scoped_attempt_timings AS (
    -- One row per proposal: match the chosen earliest success to that same attempt.
    SELECT j.proposal_ekey,
      MIN(p.created_on) AS first_attempt_created_at,
      ARRAY_AGG(
        IF(p.status = 'success' AND p.payment_on >= j.initiated_at
          AND p.payment_on <= j.observation_end, p.created_on, NULL)
        IGNORE NULLS ORDER BY p.payment_on, p.created_on, p.payment_attempt_id LIMIT 1
      )[SAFE_OFFSET(0)] AS success_attempt_created_at
    FROM journey_instances j
    LEFT JOIN payment_records p ON p.client_reference_id = j.proposal_ekey
    WHERE j.matched_attempts > 0
    GROUP BY j.proposal_ekey
  )
SELECT label, COUNT(*) AS starting_cases, COUNTIF(end_at IS NULL) AS missing_end,
 COUNTIF(end_at < start_at) AS negative_order, COUNTIF(end_at >= start_at) AS valid_duration,
 APPROX_QUANTILES(IF(end_at >= start_at,TIMESTAMP_DIFF(end_at,start_at,SECOND),NULL),100)[SAFE_OFFSET(50)] AS p50_s,
 APPROX_QUANTILES(IF(end_at >= start_at,TIMESTAMP_DIFF(end_at,start_at,SECOND),NULL),100)[SAFE_OFFSET(80)] AS p80_s,
 APPROX_QUANTILES(IF(end_at >= start_at,TIMESTAMP_DIFF(end_at,start_at,SECOND),NULL),100)[SAFE_OFFSET(90)] AS p90_s,
 APPROX_QUANTILES(IF(end_at >= start_at,TIMESTAMP_DIFF(end_at,start_at,SECOND),NULL),100)[SAFE_OFFSET(95)] AS p95_s,
 APPROX_QUANTILES(IF(end_at >= start_at,TIMESTAMP_DIFF(end_at,start_at,SECOND),NULL),100)[SAFE_OFFSET(99)] AS p99_s
FROM journey_instances
LEFT JOIN scoped_attempt_timings USING (proposal_ekey), UNNEST([
 STRUCT('01 S1 to PayIn success' AS label, initiated_at AS start_at, payin_success_at AS end_at),
 STRUCT('02 PayIn success to proposal payment_done', payin_success_at, payment_done_at),
 STRUCT('03 payment_done to pi_pending', payment_done_at, pi_pending_at),
 STRUCT('04 pi_pending to pi_scheduled', pi_pending_at, pi_scheduled_at),
 STRUCT('05 pi_scheduled to pi_approved', pi_scheduled_at, pi_approved_at),
 STRUCT('06 pi_approved to policy_ready', pi_approved_at, policy_ready_at),
 STRUCT('07 payment_done to data_pending', payment_done_at, data_pending_at),
 STRUCT('08 data_pending to policy_ready', data_pending_at, policy_ready_at),
 STRUCT('09 data_pending to refund_ready', data_pending_at, refund_ready_at),
 STRUCT('10 pi_pending to pi_rejected', pi_pending_at, pi_rejected_at),
 STRUCT('11 pi_scheduled to pi_rejected', pi_scheduled_at, pi_rejected_at),
 STRUCT('12 pi_pending to pi_cancelled', pi_pending_at, pi_cancelled_at),
 STRUCT('13 pi_scheduled to pi_cancelled', pi_scheduled_at, pi_cancelled_at),
 STRUCT('14 pi_rejected to refund_ready', pi_rejected_at, refund_ready_at),
 STRUCT('15 pi_cancelled to refund_ready', pi_cancelled_at, refund_ready_at),
 STRUCT('16 refund_ready to refund_issued', refund_ready_at, refund_issued_at),
 STRUCT('17 PayIn success to policy_ready (all paths)', payin_success_at, policy_ready_at),
 STRUCT('18 policy_ready to corroborated S0', policy_ready_at, IF(motor_policy_corroborated_at IS NOT NULL,proposal_issue_proof_at,NULL)),
 STRUCT('19 S1 to corroborated S0', initiated_at, IF(motor_policy_corroborated_at IS NOT NULL,proposal_issue_proof_at,NULL)),
 STRUCT('20 S1 to proposal refund_issued', initiated_at, refund_issued_at)
 ,STRUCT('21 pi_pending to pi_approved', pi_pending_at, pi_approved_at)
 ,STRUCT('22 pi_pending to pi_not_scheduled_by_user', pi_pending_at, pi_not_scheduled_at)
 ,STRUCT('23 payment_done to policy_ready', payment_done_at, policy_ready_at)
 ,STRUCT('24 PayIn success to pi_pending', payin_success_at, pi_pending_at)
 ,STRUCT('25 PayIn success to refund_issued', payin_success_at, refund_issued_at)
 ,STRUCT('26 S1 to terminated', initiated_at, terminated_at)
 ,STRUCT('27 S1 to first scoped attempt created', initiated_at, first_attempt_created_at)
 ,STRUCT('28 success attempt created to same attempt PayIn success', success_attempt_created_at, payin_success_at)
]) WHERE matched_attempts > 0 AND start_at IS NOT NULL GROUP BY label ORDER BY label;
