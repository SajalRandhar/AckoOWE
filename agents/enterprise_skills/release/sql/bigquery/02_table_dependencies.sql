-- Per-table usage/lineage evidence from referenced_tables, not proof of app state.
WITH jobs AS (
 SELECT job_id, user_email, creation_time,
  query_info.query_hashes.normalized_literals AS query_hash, referenced_tables,
  destination_table, statement_type
 FROM `PROJECT_ID.region-asia-south1.INFORMATION_SCHEMA.JOBS_BY_PROJECT`
 WHERE creation_time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 30 DAY)
   AND job_type = 'QUERY' AND (statement_type IS NULL OR statement_type != 'SCRIPT')
)
SELECT j.user_email, j.query_hash, j.statement_type,
  CONCAT(t.project_id,'.',t.dataset_id,'.',t.table_id) AS input_table,
  IF(j.destination_table IS NULL,NULL,CONCAT(j.destination_table.project_id,'.',j.destination_table.dataset_id,'.',j.destination_table.table_id)) AS output_table,
  COUNT(DISTINCT j.job_id) AS jobs
FROM jobs j, UNNEST(j.referenced_tables) AS t
GROUP BY 1,2,3,4,5
ORDER BY jobs DESC;
