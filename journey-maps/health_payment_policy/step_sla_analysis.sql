-- GoogleSQL, storm-wall-185017, asia-south1. Read-only interval percentile analysis.
-- Run order: journey_replay_ctes.sql, then this final SELECT.
-- One numbered label per measured transition pair across the journey and its branch states.
-- Percentile rule: p50 is the headline, p95 the tail; mean is not reported.
-- Interval validity: end_at >= start_at required; labels whose starting_cases is 0 are dropped
-- from step_sla_results.json; valid + missing_end + negative_order must equal starting_cases.
SELECT label, COUNT(*) AS starting_cases, COUNTIF(end_at IS NULL) AS missing_end,
 COUNTIF(end_at < start_at) AS negative_order, COUNTIF(end_at >= start_at) AS valid_duration,
 APPROX_QUANTILES(IF(end_at >= start_at,TIMESTAMP_DIFF(end_at,start_at,SECOND),NULL),100)[SAFE_OFFSET(50)] AS p50_s,
 APPROX_QUANTILES(IF(end_at >= start_at,TIMESTAMP_DIFF(end_at,start_at,SECOND),NULL),100)[SAFE_OFFSET(80)] AS p80_s,
 APPROX_QUANTILES(IF(end_at >= start_at,TIMESTAMP_DIFF(end_at,start_at,SECOND),NULL),100)[SAFE_OFFSET(90)] AS p90_s,
 APPROX_QUANTILES(IF(end_at >= start_at,TIMESTAMP_DIFF(end_at,start_at,SECOND),NULL),100)[SAFE_OFFSET(95)] AS p95_s,
 APPROX_QUANTILES(IF(end_at >= start_at,TIMESTAMP_DIFF(end_at,start_at,SECOND),NULL),100)[SAFE_OFFSET(99)] AS p99_s
FROM journey_instances, UNNEST([
 STRUCT('01 S1 to PayIn success' AS label, initiated_at AS start_at, payin_success_at AS end_at),
 STRUCT('02 S1 to policy ledger issuance (fresh journeys)', initiated_at, IF(pre_existing_issuance, NULL, issue_proof_at)),
 STRUCT('03 PayIn success to policy ledger issuance (fresh journeys)', payin_success_at, IF(pre_existing_issuance, NULL, issue_proof_at)),
 STRUCT('04 S1 to corroborated ABR issuance (fresh journeys)', initiated_at, IF(pre_existing_issuance, NULL, abr_issuance_ts)),
 STRUCT('05 S1 to medical evaluation required', initiated_at, medical_eval_at),
 STRUCT('06 S1 to re-proposed', initiated_at, reproposed_at),
 STRUCT('07 S1 to withdrawn', initiated_at, withdrawn_at),
 STRUCT('08 S1 to rejected', initiated_at, rejected_at),
 STRUCT('09 S1 to mandate payment successful', initiated_at, mandate_payment_at),
 STRUCT('10 S1 to first refund record created (fresh journeys)', initiated_at, IF(pre_existing_issuance, NULL, first_refund_created_at)),
 STRUCT('11 PayIn success to first refund record created (fresh journeys)', payin_success_at, IF(pre_existing_issuance, NULL, first_refund_created_at)),
 STRUCT('12 Already-issued payments: S1 to fresh policy-period record', initiated_at, IF(pre_existing_issuance, issue_proof_at, NULL))
])
WHERE start_at IS NOT NULL GROUP BY label ORDER BY label;
