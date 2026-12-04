-- GoogleSQL, storm-wall-185017, asia-south1. Read-only compensation-arm record-age analysis.
-- Run order: journey_replay_ctes.sql, then this final SELECT.
-- Record-level created_on -> updated_on quantiles for refund records joined to scoped attempts,
-- by status. This is a RECORD-UPDATE PROXY for refund completion, NOT bank-settlement evidence.
SELECT r.status, COUNT(*) AS refund_records,
  COUNTIF(r.updated_on >= r.created_on) AS non_negative,
  APPROX_QUANTILES(IF(r.updated_on >= r.created_on,
    TIMESTAMP_DIFF(r.updated_on, r.created_on, SECOND), NULL), 100)[SAFE_OFFSET(50)] AS p50_s,
  APPROX_QUANTILES(IF(r.updated_on >= r.created_on,
    TIMESTAMP_DIFF(r.updated_on, r.created_on, SECOND), NULL), 100)[SAFE_OFFSET(80)] AS p80_s,
  APPROX_QUANTILES(IF(r.updated_on >= r.created_on,
    TIMESTAMP_DIFF(r.updated_on, r.created_on, SECOND), NULL), 100)[SAFE_OFFSET(90)] AS p90_s,
  APPROX_QUANTILES(IF(r.updated_on >= r.created_on,
    TIMESTAMP_DIFF(r.updated_on, r.created_on, SECOND), NULL), 100)[SAFE_OFFSET(95)] AS p95_s,
  APPROX_QUANTILES(IF(r.updated_on >= r.created_on,
    TIMESTAMP_DIFF(r.updated_on, r.created_on, SECOND), NULL), 100)[SAFE_OFFSET(99)] AS p99_s
FROM refund_records r
WHERE r.payment_id IN (
  SELECT p.payment_attempt_id
  FROM journey_instances j
  JOIN attempt_proposals p ON p.proposalid = j.proposalid
)
GROUP BY r.status
ORDER BY refund_records DESC;
