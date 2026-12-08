-- Read-only replay of the status evidence recorded by Auto Policy.
-- A suffixed policy_number is its own key. The numeric row version is separate.
WITH source AS (
  SELECT
    UPPER(TRIM(policy_number)) AS policy_number,
    UPPER(TRIM(end_point)) AS upload_endpoint,
    COALESCE(NULLIF(UPPER(TRIM(status)), ''), 'UNKNOWN') AS recorded_status,
    COALESCE(last_updated_on, created_on) AS recorded_at
  FROM `__VAHAN_UPLOAD_TABLE__`
  WHERE NULLIF(TRIM(policy_number), '') IS NOT NULL
    AND UPPER(TRIM(end_point)) IN ('OLD_VEHICLE_URL', 'NEW_VEHICLE_URL')
    AND COALESCE(last_updated_on, created_on) IS NOT NULL
), observations AS (
  SELECT
    policy_number,
    upload_endpoint,
    recorded_at,
    IF(COUNT(DISTINCT recorded_status) = 1, MIN(recorded_status), 'AMBIGUOUS') AS observed_status,
    LOGICAL_OR(recorded_status = 'FAILURE') AS includes_failure
  FROM source
  GROUP BY policy_number, upload_endpoint, recorded_at
), latest AS (
  SELECT
    policy_number,
    upload_endpoint,
    REGEXP_REPLACE(policy_number, r'/[0-9]+$', '') AS base_policy_number,
    SAFE_CAST(REGEXP_EXTRACT(policy_number, r'/([0-9]+)$') AS INT64) AS policy_suffix,
    observed_status AS latest_status,
    recorded_at AS latest_status_at_utc,
    includes_failure AS latest_includes_failure,
    LEAD(observed_status) OVER status_order AS previous_recorded_status,
    MIN(IF(includes_failure, recorded_at, NULL)) OVER policy_endpoint AS first_recorded_failure_at_utc,
    MAX(IF(includes_failure, recorded_at, NULL)) OVER policy_endpoint AS last_recorded_failure_at_utc,
    COUNTIF(includes_failure) OVER policy_endpoint AS recorded_failure_observations
  FROM observations
  QUALIFY ROW_NUMBER() OVER status_order = 1
  WINDOW policy_endpoint AS (PARTITION BY policy_number, upload_endpoint),
         status_order AS (policy_endpoint ORDER BY recorded_at DESC)
), replay AS (
  SELECT
    * EXCEPT(base_policy_number),
    COALESCE(policy_suffix < MAX(policy_suffix) OVER (PARTITION BY base_policy_number), FALSE)
      AS newer_policy_version_seen,
    LOGICAL_OR(latest_status = 'UPLOADED') OVER (PARTITION BY policy_number)
      AS uploaded_on_an_endpoint
  FROM latest
)
SELECT
  policy_number,
  policy_suffix,
  upload_endpoint,
  latest_status,
  previous_recorded_status,
  first_recorded_failure_at_utc,
  last_recorded_failure_at_utc,
  latest_status_at_utc,
  recorded_failure_observations,
  newer_policy_version_seen,
  uploaded_on_an_endpoint
FROM replay
WHERE latest_includes_failure;
