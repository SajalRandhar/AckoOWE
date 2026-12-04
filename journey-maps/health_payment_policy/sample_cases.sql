-- GoogleSQL, storm-wall-185017, asia-south1. Read-only representative case excerpts.
-- Run order: journey_replay_ctes.sql, then promise_outcomes.sql up to and including the
-- promise_instances CTE, then this final SELECT. One representative pseudonymous case
-- per promise outcome class (earliest case_hash). No raw business keys or PII projected.
SELECT * FROM (
  SELECT
    promise_outcome,
    TO_HEX(SHA256(CONCAT('<fresh per-run salt - not committed>:', proposalid))) AS case_hash,
    outcome AS journey_outcome,
    status_observed_by_cutoff,
    stage_observed_by_cutoff,
    matched_attempts,
    pending_attempts,
    failed_attempts,
    other_attempts,
    LTRIM(IFNULL(policy_match_paths, ''), '|') AS policy_match_paths,
    abr_issuance_in_window,
    refund_record_count,
    refunded_record_count,
    refund_statuses,
    success_payment_amount,
    refunded_amount_total,
    full_refund_amount_coverage,
    TIMESTAMP_DIFF(payin_success_at, initiated_at, SECOND) AS s1_to_payin_s,
    TIMESTAMP_DIFF(IF(pre_existing_issuance, NULL, issue_proof_at), initiated_at, SECOND) AS s1_to_issue_s,
    TIMESTAMP_DIFF(first_refund_created_at, initiated_at, SECOND) AS s1_to_first_refund_created_s,
    TIMESTAMP_DIFF(last_refunded_updated_at, initiated_at, SECOND) AS s1_to_refund_arm_completion_s,
    TIMESTAMP_DIFF(observation_end, initiated_at, SECOND) AS observed_age_s,
    ROW_NUMBER() OVER (PARTITION BY promise_outcome
      ORDER BY TO_HEX(SHA256(CONCAT('<fresh per-run salt - not committed>:', proposalid)))) AS pick
  FROM promise_instances
)
WHERE pick = 1
ORDER BY promise_outcome;
