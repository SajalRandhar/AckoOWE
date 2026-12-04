-- GoogleSQL, storm-wall-185017, asia-south1. Read-only promise-level classification.
-- Run order: journey_replay_ctes.sql, then this file (CTEs), then the final SELECT.
-- One row per scoped journey. The customer promise is disjunctive: the policy is issued
-- (issuance arm: policy-ledger record corroborated by the analytics issuance derivation)
-- OR the captured amount is refunded (refund arm: payinservice refund records; settlement to
-- the customer's bank is NOT observable in the warehouse, so refund classes are explicitly
-- unverified at settlement level). Payments on already-issued policies (renewal/instalment)
-- are reported but sit outside the promise denominators.
-- case_hash is a salted SHA256 of the journey key; the per-run salt is NOT committed.
-- Per-case monetary amounts are sensitive: retained only for the refund amount-coverage check.
,scoped_attempt_ids AS (
  SELECT j.proposalid, p.payment_attempt_id, p.amount, p.status, p.payment_on
  FROM journey_instances j
  JOIN attempt_proposals p ON p.proposalid = j.proposalid
),
success_attempt AS (
  SELECT proposalid, amount AS success_payment_amount
  FROM scoped_attempt_ids
  WHERE status = 'success' AND payment_on IS NOT NULL
  QUALIFY ROW_NUMBER() OVER (PARTITION BY proposalid ORDER BY payment_on, payment_attempt_id) = 1
),
refunded_amounts AS (
  SELECT s.proposalid,
    SUM(IF(r.status = 'refunded', r.amount, 0)) AS refunded_amount_total
  FROM scoped_attempt_ids s
  LEFT JOIN refund_records r ON r.payment_id = s.payment_attempt_id
  GROUP BY s.proposalid
),
promise_instances AS (
  SELECT
    j.*,
    ra.refunded_amount_total,
    sa.success_payment_amount,
    IF(sa.success_payment_amount IS NULL, NULL,
      ra.refunded_amount_total >= sa.success_payment_amount) AS full_refund_amount_coverage,
    CASE
      WHEN j.proposal_number IS NULL THEN 'no_snapshot_unclassified_linkage_gap'
      WHEN j.pre_existing_issuance THEN 'payment_on_already_issued_policy_renewal_instalment'
      WHEN j.issue_proof_at IS NOT NULL AND j.abr_issuance_in_window
        THEN 'promise_met_policy_issued'
      WHEN j.refunded_record_count > 0 AND sa.success_payment_amount IS NOT NULL
        AND ra.refunded_amount_total >= sa.success_payment_amount
        THEN 'promise_refund_warehouse_evidence_settlement_unverified'
      WHEN j.refunded_record_count > 0
        THEN 'refund_refunded_partial_amount_review'
      WHEN j.issue_proof_at IS NOT NULL
        THEN 'issuance_signal_uncorroborated_investigate'
      WHEN j.abr_issuance_in_window
        THEN 'abr_issuance_without_policy_ledger_record_investigate'
      WHEN j.refund_record_count > 0
        THEN 'refund_initiated_not_successful_by_cutoff'
      WHEN j.manual_refund_status = 'refunded'
        THEN 'proposal_says_refunded_no_payin_refund_record'
      WHEN j.payin_success_at IS NULL AND j.failed_attempts = j.matched_attempts
        THEN 'no_capture_all_attempts_failed_no_refund_obligation'
      WHEN j.payin_success_at IS NULL
        THEN 'no_capture_promise_open_or_abandoned_no_refund_obligation'
      ELSE 'payin_success_no_issuance_no_refund_evidence'
    END AS promise_outcome
  FROM journey_instances j
  LEFT JOIN refunded_amounts ra USING (proposalid)
  LEFT JOIN success_attempt sa USING (proposalid)
)
SELECT
  TO_HEX(SHA256(CONCAT('<fresh per-run salt - not committed>:', proposalid))) AS case_hash,
  outcome AS journey_outcome,
  promise_outcome,
  status_observed_by_cutoff,
  stage_observed_by_cutoff,
  LTRIM(IFNULL(policy_match_paths, ''), '|') AS policy_match_paths,
  issue_proof_at IS NOT NULL AS issue_proven,
  abr_issuance_in_window,
  refund_record_count,
  refunded_record_count,
  refund_statuses,
  success_payment_amount,
  refunded_amount_total,
  full_refund_amount_coverage,
  TIMESTAMP_DIFF(payin_success_at, initiated_at, SECOND) AS s1_to_payin_s,
  TIMESTAMP_DIFF(IF(pre_existing_issuance, NULL, issue_proof_at), initiated_at, SECOND) AS s1_to_issue_s,
  TIMESTAMP_DIFF(IF(pre_existing_issuance, NULL, abr_issuance_ts), initiated_at, SECOND) AS s1_to_abr_issue_s,
  TIMESTAMP_DIFF(first_refund_created_at, initiated_at, SECOND) AS s1_to_first_refund_created_s,
  TIMESTAMP_DIFF(first_refund_created_at, payin_success_at, SECOND) AS payin_to_first_refund_created_s,
  TIMESTAMP_DIFF(last_refunded_updated_at, first_refund_created_at, SECOND) AS first_refund_created_to_last_refunded_updated_s,
  TIMESTAMP_DIFF(last_refunded_updated_at, initiated_at, SECOND) AS s1_to_refund_arm_completion_s,
  TIMESTAMP_DIFF(observation_end, initiated_at, SECOND) AS observed_age_s
FROM promise_instances
ORDER BY promise_outcome, case_hash;
