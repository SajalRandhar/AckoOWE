-- Read-only: Vahan upload attempts per issued car/bike policy. Source: Google BigQuery (GBQ).
-- 1) one row per issued policy; 2) one row per policy + attempt id; 3) attempts joined to issuance in the JOIN
-- so policies with no qualifying attempt are kept; 4) final shape chosen by the renderer.
WITH issued AS (
  SELECT
    TRIM(policy_number) AS policy_number,
    issue_date
  FROM `__ISSUANCE_TABLE__`
  WHERE vehicle_type IN ('car', 'bike')
    AND issue_date IS NOT NULL
    AND NULLIF(TRIM(policy_number), '') IS NOT NULL
    __ISSUED_RANGE__
  QUALIFY ROW_NUMBER() OVER (PARTITION BY TRIM(policy_number) ORDER BY issue_date, id) = 1
), attempts AS (
  SELECT
    TRIM(policy_number) AS policy_number,
    id AS vahan_attempt_id,
    MIN(created_on) OVER (PARTITION BY TRIM(policy_number), id) AS attempt_created_on,
    COALESCE(NULLIF(UPPER(TRIM(status)), ''), 'UNKNOWN') AS status,
    UPPER(TRIM(end_point)) AS upload_endpoint,
    last_updated_on,
    update_id
  FROM `__UPLOAD_STATUS_TABLE__`
  WHERE NULLIF(TRIM(policy_number), '') IS NOT NULL
    AND id IS NOT NULL
  QUALIFY ROW_NUMBER() OVER (
    PARTITION BY TRIM(policy_number), id
    ORDER BY last_updated_on DESC, update_id DESC
  ) = 1
), joined AS (
  SELECT
    i.policy_number,
    i.issue_date,
    a.vahan_attempt_id,
    a.attempt_created_on,
    a.status,
    a.upload_endpoint,
    a.last_updated_on,
    DATE_DIFF(DATE(a.attempt_created_on, 'Asia/Kolkata'), i.issue_date, DAY) AS days_since_issuance
  FROM issued AS i
  LEFT JOIN attempts AS a
    ON a.policy_number = i.policy_number
   AND DATE(a.attempt_created_on, 'Asia/Kolkata') >= i.issue_date
)
__FINAL_SELECT__
