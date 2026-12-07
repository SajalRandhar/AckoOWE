-- Identify failed/repeated queries and candidate workload regressions.
SELECT DATE(creation_time) AS job_date,
 user_email,
 query_info.query_hashes.normalized_literals AS normalized_query_hash,
 COUNT(*) AS runs,
 COUNTIF(error_result IS NOT NULL) AS failed,
 ROUND(SUM(COALESCE(total_slot_ms,0))/1000,1) AS slot_seconds,
 ROUND(AVG(TIMESTAMP_DIFF(end_time,start_time,SECOND)),1) AS avg_seconds
FROM `PROJECT_ID.region-asia-south1.INFORMATION_SCHEMA.JOBS_BY_PROJECT`
WHERE creation_time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(),INTERVAL 30 DAY)
 AND job_type='QUERY' AND (statement_type IS NULL OR statement_type != 'SCRIPT')
GROUP BY 1,2,3
ORDER BY job_date DESC, slot_seconds DESC;
