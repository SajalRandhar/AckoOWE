-- GoogleSQL, storm-wall-185017, asia-south1. Read-only per-case timing extract.
-- Run order: journey_replay_ctes.sql, then this final SELECT. One row per scoped journey.
-- case_hash is a salted SHA256 of the journey key; the per-run salt is NOT committed.
-- Treat hashes as re-identifiable pseudonyms and restrict access to the artifact set.
SELECT TO_HEX(SHA256(CONCAT('<fresh per-run salt - not committed>:', proposalid))) AS case_hash,
  outcome,
  pre_existing_issuance,
  status_observed_by_cutoff,
  stage_observed_by_cutoff,
  matched_attempts,
  pending_attempts,
  failed_attempts,
  other_attempts,
  TIMESTAMP_DIFF(payin_success_at, initiated_at, SECOND) AS s1_to_payin_success_s,
  TIMESTAMP_DIFF(IF(pre_existing_issuance, NULL, issue_proof_at), initiated_at, SECOND) AS s1_to_issue_proof_s,
  TIMESTAMP_DIFF(IF(pre_existing_issuance, NULL, abr_issuance_ts), initiated_at, SECOND) AS s1_to_abr_issuance_s,
  TIMESTAMP_DIFF(IF(pre_existing_issuance, NULL, issue_proof_at), payin_success_at, SECOND) AS payin_to_issue_proof_s,
  TIMESTAMP_DIFF(medical_eval_at, initiated_at, SECOND) AS s1_to_medical_eval_s,
  TIMESTAMP_DIFF(reproposed_at, initiated_at, SECOND) AS s1_to_reproposed_s,
  TIMESTAMP_DIFF(rejected_at, initiated_at, SECOND) AS s1_to_rejected_s,
  TIMESTAMP_DIFF(withdrawn_at, initiated_at, SECOND) AS s1_to_withdrawn_s,
  TIMESTAMP_DIFF(mandate_payment_at, initiated_at, SECOND) AS s1_to_mandate_payment_s,
  TIMESTAMP_DIFF(IF(pre_existing_issuance, NULL, first_refund_created_at), initiated_at, SECOND) AS s1_to_first_refund_created_s,
  TIMESTAMP_DIFF(IF(pre_existing_issuance, NULL, first_refund_created_at), payin_success_at, SECOND) AS payin_to_first_refund_created_s,
  TIMESTAMP_DIFF(IF(pre_existing_issuance, issue_proof_at, NULL), initiated_at, SECOND) AS s1_to_fresh_policy_record_s,
  ARRAY(SELECT lbl FROM UNNEST([
    STRUCT('01' AS lbl, initiated_at AS start_at, payin_success_at AS end_at),
    STRUCT('02', initiated_at, IF(pre_existing_issuance, NULL, issue_proof_at)),
    STRUCT('03', payin_success_at, IF(pre_existing_issuance, NULL, issue_proof_at)),
    STRUCT('04', initiated_at, IF(pre_existing_issuance, NULL, abr_issuance_ts)),
    STRUCT('05', initiated_at, medical_eval_at),
    STRUCT('06', initiated_at, reproposed_at),
    STRUCT('07', initiated_at, withdrawn_at),
    STRUCT('08', initiated_at, rejected_at),
    STRUCT('09', initiated_at, mandate_payment_at),
    STRUCT('10', initiated_at, IF(pre_existing_issuance, NULL, first_refund_created_at)),
    STRUCT('11', payin_success_at, IF(pre_existing_issuance, NULL, first_refund_created_at)),
    STRUCT('12', initiated_at, IF(pre_existing_issuance, issue_proof_at, NULL))
  ]) WHERE end_at < start_at) AS negative_order_interval_ids,
  TIMESTAMP_DIFF(observation_end, initiated_at, SECOND) AS observed_age_s
FROM journey_instances ORDER BY outcome, case_hash;
