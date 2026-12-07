-- Query fingerprint and workload table. Replace PROJECT_ID and region with your own approved location.
-- GoogleSQL, permission: bigquery.jobs.listAll. Metadata can include sensitive user IDs.
DECLARE lookback_days INT64 DEFAULT 30;
WITH jobs AS (
 SELECT project_id, job_id, user_email, creation_time, statement_type, job_type,
   query_info.query_hashes.normalized_literals AS normalized_query_hash,
   total_slot_ms, total_bytes_billed, cache_hit, error_result,
   labels, destination_table, referenced_tables
 FROM `PROJECT_ID.region-asia-south1.INFORMATION_SCHEMA.JOBS_BY_PROJECT`
 WHERE creation_time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL lookback_days DAY)
   AND job_type='QUERY'
   AND (statement_type IS NULL OR statement_type != 'SCRIPT')
)
SELECT COALESCE(normalized_query_hash, CONCAT('unhashed:',job_id)) AS query_pattern,
  user_email, statement_type,
  COUNT(*) AS executions,
  COUNTIF(error_result IS NOT NULL) AS failed_jobs,
  SUM(COALESCE(total_slot_ms,0)) AS slot_ms,
  SUM(COALESCE(total_bytes_billed,0)) AS bytes_billed,
  MIN(creation_time) AS first_seen, MAX(creation_time) AS last_seen
FROM jobs
GROUP BY 1,2,3
ORDER BY executions DESC, slot_ms DESC;
