WITH observations AS (
  SELECT
    UPPER(TRIM(policy_number)) AS policy_key,
    UPPER(TRIM(end_point)) AS endpoint,
    COALESCE(last_updated_on, created_on) AS recorded_at,
    IF(COUNT(DISTINCT COALESCE(UPPER(TRIM(status)), 'UNKNOWN')) = 1,
       MIN(COALESCE(UPPER(TRIM(status)), 'UNKNOWN')), 'AMBIGUOUS') AS status
  FROM `__VAHAN_UPLOAD_TABLE__`
  WHERE REGEXP_CONTAINS(TRIM(policy_number), r'/[0-9]+$')
    AND UPPER(TRIM(end_point)) IN ('OLD_VEHICLE_URL', 'NEW_VEHICLE_URL')
    AND COALESCE(last_updated_on, created_on) IS NOT NULL
  GROUP BY policy_key, endpoint, recorded_at
), ordered AS (
  SELECT *, LAG(status) OVER history AS prior_status, LAG(recorded_at) OVER history AS prior_at
  FROM observations
  WINDOW history AS (PARTITION BY policy_key, endpoint ORDER BY recorded_at)
), transitions AS (
  SELECT policy_key, endpoint, recorded_at, COALESCE(prior_status, 'ENTRY') AS from_status, status,
         TIMESTAMP_DIFF(recorded_at, prior_at, MILLISECOND) / 60000.0 AS elapsed_minutes
  FROM ordered
  WHERE recorded_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 7 DAY)
    AND prior_status IS DISTINCT FROM status
)
SELECT from_status, status AS to_status, GROUPING(status) = 1 AS node_rollup, COUNT(*) AS observations,
       COUNT(DISTINCT CONCAT(policy_key, '|', endpoint)) AS cases,
       COUNT(elapsed_minutes) AS timed,
       APPROX_QUANTILES(elapsed_minutes, 100)[SAFE_OFFSET(50)] AS p50,
       APPROX_QUANTILES(elapsed_minutes, 100)[SAFE_OFFSET(60)] AS p60,
       APPROX_QUANTILES(elapsed_minutes, 100)[SAFE_OFFSET(90)] AS p90,
       APPROX_QUANTILES(elapsed_minutes, 100)[SAFE_OFFSET(95)] AS p95,
       FORMAT_TIMESTAMP('%FT%TZ', MAX(recorded_at)) AS latest_at,
       FORMAT_TIMESTAMP('%FT%TZ', CURRENT_TIMESTAMP()) AS observed_at
FROM transitions
GROUP BY GROUPING SETS ((from_status, status), (from_status))
