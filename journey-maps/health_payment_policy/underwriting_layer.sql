-- Underwriting / medical-evaluation layer between S1 (first payin attempt) and S0 (policy issued).
-- Companion to journey_replay_ctes.sql (same WITH chain; repeated in each statement below).
-- Cohort: health payin attempts created 2026-11-19 10:00-12:00 IST, observed through 2026-12-04 10:00 IST.
-- Read-only SELECTs only; salt placeholder <fresh per-run salt - not committed> must be replaced per run and never committed.
WITH
  settings AS (
    SELECT
      TIMESTAMP('2026-11-19 10:00:00+05:30') AS cohort_start,
      TIMESTAMP('2026-11-19 12:00:00+05:30') AS cohort_end,
      TIMESTAMP('2026-12-04 10:00:00+05:30') AS observation_end,
      168 AS illustrative_sla_hours
  ),
  payment_records AS (
    SELECT id AS payment_attempt_id, client_reference_id AS order_ref,
      status, payment_on, amount, created_on, updated_on
    FROM `storm-wall-185017.payinservice_silver.payment`
    CROSS JOIN settings
    WHERE updated_on >= cohort_start AND updated_on < CURRENT_TIMESTAMP()
      AND created_on >= cohort_start AND created_on < observation_end
      AND lob = 'health'
      AND NULLIF(client_reference_id, '') IS NOT NULL
    QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY updated_on DESC, _silver_updated_at DESC) = 1
  ),
  attempt_proposals AS (
    SELECT p.payment_attempt_id, p.order_ref, o.proposalid,
      p.status, p.payment_on, p.amount, p.created_on, p.updated_on
    FROM payment_records p
    JOIN `storm-wall-185017.mongo_sureos_silver_health.order_flat` o ON o.orderid = p.order_ref
  ),
  journey_attempts AS (
    SELECT proposalid, MIN(created_on) AS initiated_at, COUNT(*) AS matched_attempts
    FROM attempt_proposals
    CROSS JOIN settings
    GROUP BY proposalid
    HAVING MIN(created_on) >= ANY_VALUE(settings.cohort_start)
       AND MIN(created_on) < ANY_VALUE(settings.cohort_end)
  ),
  proposal_snapshots AS (
    SELECT s.proposalid, s.proposalnumber AS proposal_number,
      s.updatedon AS proposal_updated_at, s.stage AS current_stage, s.status AS current_status
    FROM `storm-wall-185017.mongo_sureos_silver_health.proposal_flat` s
    JOIN journey_attempts j ON j.proposalid = s.proposalid
    CROSS JOIN settings
    WHERE s.updatedon >= TIMESTAMP_SUB(cohort_start, INTERVAL 365 DAY)
      AND s.updatedon < CURRENT_TIMESTAMP()
    QUALIFY ROW_NUMBER() OVER (
      PARTITION BY s.proposalid ORDER BY s.updatedon DESC, s._silver_updated_at DESC, s._id DESC
    ) = 1
  ),
  journey_keys AS (
    SELECT j.proposalid, j.initiated_at, s.proposal_number
    FROM journey_attempts j LEFT JOIN proposal_snapshots s USING (proposalid)
  ),
  policy_records AS (
    SELECT p.proposalid AS pol_proposalid,
      p.metadata_proposal_number AS pol_meta_proposal_number,
      p.proposaldata_previous_proposal_id AS pol_prev_proposal_id,
      SAFE.TIMESTAMP(p.createdon) AS pol_created
    FROM `storm-wall-185017.mongo_sureos_silver_health.policy_header_flat` p
    CROSS JOIN settings
    WHERE p.updatedon <= observation_end
      AND NULLIF(p.policynumber, '') IS NOT NULL
      AND SAFE.TIMESTAMP(p.createdon) IS NOT NULL
  ),
  policy_evidence AS (
    SELECT k.proposalid,
      MIN(q.pol_created) AS first_policy_ever,
      MIN(IF(q.pol_created BETWEEN k.initiated_at AND settings.observation_end,
        q.pol_created, NULL)) AS first_policy_in_window
    FROM journey_keys k
    LEFT JOIN policy_records q
      ON (q.pol_proposalid = k.proposalid
        OR q.pol_meta_proposal_number = k.proposal_number
        OR q.pol_prev_proposal_id = k.proposalid)
    CROSS JOIN settings
    GROUP BY k.proposalid
  ),
  version_states AS (
    SELECT v.proposalid,
      MIN(IF(v.stage = 'policy_created', SAFE.TIMESTAMP(v.createdon), NULL)) AS policy_created_stage_at
    FROM `storm-wall-185017.mongo_sureos_silver_health.proposal_versions_flat` v
    JOIN journey_attempts j ON j.proposalid = v.proposalid
    CROSS JOIN settings
    WHERE v.updatedon >= TIMESTAMP_SUB(cohort_start, INTERVAL 400 DAY)
      AND v.updatedon < CURRENT_TIMESTAMP()
      AND NULLIF(v.proposalid, '') IS NOT NULL
    GROUP BY v.proposalid
  ),
  journey_instances AS (
    SELECT k.proposalid, k.proposal_number, k.initiated_at,
      pe.first_policy_in_window,
      IF(IFNULL(pe.first_policy_ever, TIMESTAMP '9999-12-31') < k.initiated_at
        OR IFNULL(v.policy_created_stage_at, TIMESTAMP '9999-12-31') < k.initiated_at,
        TRUE, FALSE) AS pre_existing_issuance
    FROM journey_keys k
    LEFT JOIN policy_evidence pe USING (proposalid)
    LEFT JOIN version_states v USING (proposalid)
  )

-- Statement 1: underwriting eligibility + disposition for the 112 scoped journeys
-- (health_gold.health_risk_assessment_proposal_dim, keyed on the current proposalid space).
SELECT
  COUNT(DISTINCT j.proposalid) AS journeys_total,
  COUNT(DISTINCT d.proposalid) AS journeys_in_dim,
  COUNTIF(d.fresh_renewal = 'FRESH') AS dim_fresh,
  COUNTIF(d.fresh_renewal = 'RENEWAL') AS dim_renewal,
  COUNTIF(d.eligibility_status_f LIKE '%TELEMER%') AS telemer,
  COUNTIF(d.eligibility_status_f LIKE '%STP%' AND d.eligibility_status_f NOT LIKE '%TELEMER%') AS stp_only,
  COUNTIF(d.eligibility_status_f IS NULL OR d.eligibility_status_f = '') AS eligibility_null,
  COUNTIF(d.me_type IS NOT NULL AND d.me_type != '') AS with_me_type,
  COUNTIF(d.final_proposal_status = 'policy_created') AS dim_final_policy_created,
  COUNTIF(d.final_proposal_status = 'pending') AS dim_final_pending,
  COUNTIF(d.final_proposal_status = 'rejected') AS dim_final_rejected,
  COUNTIF(d.final_proposal_status = 'withdrawn') AS dim_final_withdrawn,
  COUNTIF(d.is_reproposal = 'Y') AS dim_is_reproposal,
  COUNTIF(d.payment_ts IS NOT NULL) AS dim_payment_ts_present,
  STRING_AGG(DISTINCT COALESCE(d.me_type, '-'), ' | ') AS me_type_vocab
FROM journey_instances j
LEFT JOIN `storm-wall-185017.health_gold.health_risk_assessment_proposal_dim` d ON d.proposalid = j.proposalid;
WITH
  settings AS (
    SELECT
      TIMESTAMP('2026-11-19 10:00:00+05:30') AS cohort_start,
      TIMESTAMP('2026-11-19 12:00:00+05:30') AS cohort_end,
      TIMESTAMP('2026-12-04 10:00:00+05:30') AS observation_end,
      168 AS illustrative_sla_hours
  ),
  payment_records AS (
    SELECT id AS payment_attempt_id, client_reference_id AS order_ref,
      status, payment_on, amount, created_on, updated_on
    FROM `storm-wall-185017.payinservice_silver.payment`
    CROSS JOIN settings
    WHERE updated_on >= cohort_start AND updated_on < CURRENT_TIMESTAMP()
      AND created_on >= cohort_start AND created_on < observation_end
      AND lob = 'health'
      AND NULLIF(client_reference_id, '') IS NOT NULL
    QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY updated_on DESC, _silver_updated_at DESC) = 1
  ),
  attempt_proposals AS (
    SELECT p.payment_attempt_id, p.order_ref, o.proposalid,
      p.status, p.payment_on, p.amount, p.created_on, p.updated_on
    FROM payment_records p
    JOIN `storm-wall-185017.mongo_sureos_silver_health.order_flat` o ON o.orderid = p.order_ref
  ),
  journey_attempts AS (
    SELECT proposalid, MIN(created_on) AS initiated_at, COUNT(*) AS matched_attempts
    FROM attempt_proposals
    CROSS JOIN settings
    GROUP BY proposalid
    HAVING MIN(created_on) >= ANY_VALUE(settings.cohort_start)
       AND MIN(created_on) < ANY_VALUE(settings.cohort_end)
  ),
  proposal_snapshots AS (
    SELECT s.proposalid, s.proposalnumber AS proposal_number,
      s.updatedon AS proposal_updated_at, s.stage AS current_stage, s.status AS current_status
    FROM `storm-wall-185017.mongo_sureos_silver_health.proposal_flat` s
    JOIN journey_attempts j ON j.proposalid = s.proposalid
    CROSS JOIN settings
    WHERE s.updatedon >= TIMESTAMP_SUB(cohort_start, INTERVAL 365 DAY)
      AND s.updatedon < CURRENT_TIMESTAMP()
    QUALIFY ROW_NUMBER() OVER (
      PARTITION BY s.proposalid ORDER BY s.updatedon DESC, s._silver_updated_at DESC, s._id DESC
    ) = 1
  ),
  journey_keys AS (
    SELECT j.proposalid, j.initiated_at, s.proposal_number
    FROM journey_attempts j LEFT JOIN proposal_snapshots s USING (proposalid)
  ),
  policy_records AS (
    SELECT p.proposalid AS pol_proposalid,
      p.metadata_proposal_number AS pol_meta_proposal_number,
      p.proposaldata_previous_proposal_id AS pol_prev_proposal_id,
      SAFE.TIMESTAMP(p.createdon) AS pol_created
    FROM `storm-wall-185017.mongo_sureos_silver_health.policy_header_flat` p
    CROSS JOIN settings
    WHERE p.updatedon <= observation_end
      AND NULLIF(p.policynumber, '') IS NOT NULL
      AND SAFE.TIMESTAMP(p.createdon) IS NOT NULL
  ),
  policy_evidence AS (
    SELECT k.proposalid,
      MIN(q.pol_created) AS first_policy_ever,
      MIN(IF(q.pol_created BETWEEN k.initiated_at AND settings.observation_end,
        q.pol_created, NULL)) AS first_policy_in_window
    FROM journey_keys k
    LEFT JOIN policy_records q
      ON (q.pol_proposalid = k.proposalid
        OR q.pol_meta_proposal_number = k.proposal_number
        OR q.pol_prev_proposal_id = k.proposalid)
    CROSS JOIN settings
    GROUP BY k.proposalid
  ),
  version_states AS (
    SELECT v.proposalid,
      MIN(IF(v.stage = 'policy_created', SAFE.TIMESTAMP(v.createdon), NULL)) AS policy_created_stage_at
    FROM `storm-wall-185017.mongo_sureos_silver_health.proposal_versions_flat` v
    JOIN journey_attempts j ON j.proposalid = v.proposalid
    CROSS JOIN settings
    WHERE v.updatedon >= TIMESTAMP_SUB(cohort_start, INTERVAL 400 DAY)
      AND v.updatedon < CURRENT_TIMESTAMP()
      AND NULLIF(v.proposalid, '') IS NOT NULL
    GROUP BY v.proposalid
  ),
  journey_instances AS (
    SELECT k.proposalid, k.proposal_number, k.initiated_at,
      pe.first_policy_in_window,
      IF(IFNULL(pe.first_policy_ever, TIMESTAMP '9999-12-31') < k.initiated_at
        OR IFNULL(v.policy_created_stage_at, TIMESTAMP '9999-12-31') < k.initiated_at,
        TRUE, FALSE) AS pre_existing_issuance
    FROM journey_keys k
    LEFT JOIN policy_evidence pe USING (proposalid)
    LEFT JOIN version_states v USING (proposalid)
  )

  ,
  refund_records AS (
    SELECT r.id AS refund_id, r.payment_id, r.status
    FROM `storm-wall-185017.payinservice_silver.refund` r
    CROSS JOIN settings
    WHERE r.updated_on >= cohort_start AND r.updated_on <= observation_end
      AND r.created_on >= cohort_start AND r.created_on <= observation_end
    QUALIFY ROW_NUMBER() OVER (PARTITION BY r.id ORDER BY r.updated_on DESC, _silver_updated_at DESC) = 1
  ),
  refund_evidence AS (
    SELECT p.proposalid, COUNTIF(r.status = 'refunded') AS refunded_records
    FROM attempt_proposals p
    LEFT JOIN refund_records r ON r.payment_id = p.payment_attempt_id
    GROUP BY p.proposalid
  )

  ,
  attempt_evidence AS (
    SELECT p.proposalid,
      MIN(IF(p.status = 'success' AND p.payment_on IS NOT NULL
        AND p.payment_on <= settings.observation_end, p.payment_on, NULL)) AS payin_success_at
    FROM attempt_proposals p
    CROSS JOIN settings
    GROUP BY p.proposalid
  )
-- Statement 2: dim disposition vs warehouse capture/issuance/refund evidence.
SELECT
  COALESCE(d.final_proposal_status, 'not_in_dim') AS dim_final_status,
  COALESCE(d.fresh_renewal, '-') AS dim_fresh_renewal,
  COUNT(*) AS journeys,
  COUNTIF(a.payin_success_at IS NOT NULL) AS captured,
  COUNTIF(a.payin_success_at IS NOT NULL AND j.first_policy_in_window IS NULL) AS captured_not_issued,
  COUNTIF(IFNULL(re.refunded_records, 0) > 0) AS with_refunded_record
FROM journey_instances j
LEFT JOIN `storm-wall-185017.health_gold.health_risk_assessment_proposal_dim` d ON d.proposalid = j.proposalid
LEFT JOIN attempt_evidence a ON a.proposalid = j.proposalid
LEFT JOIN refund_evidence re ON re.proposalid = j.proposalid
CROSS JOIN settings
GROUP BY 1, 2
ORDER BY journeys DESC;
WITH
  settings AS (
    SELECT
      TIMESTAMP('2026-11-19 10:00:00+05:30') AS cohort_start,
      TIMESTAMP('2026-11-19 12:00:00+05:30') AS cohort_end,
      TIMESTAMP('2026-12-04 10:00:00+05:30') AS observation_end,
      168 AS illustrative_sla_hours
  ),
  payment_records AS (
    SELECT id AS payment_attempt_id, client_reference_id AS order_ref,
      status, payment_on, amount, created_on, updated_on
    FROM `storm-wall-185017.payinservice_silver.payment`
    CROSS JOIN settings
    WHERE updated_on >= cohort_start AND updated_on < CURRENT_TIMESTAMP()
      AND created_on >= cohort_start AND created_on < observation_end
      AND lob = 'health'
      AND NULLIF(client_reference_id, '') IS NOT NULL
    QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY updated_on DESC, _silver_updated_at DESC) = 1
  ),
  attempt_proposals AS (
    SELECT p.payment_attempt_id, p.order_ref, o.proposalid,
      p.status, p.payment_on, p.amount, p.created_on, p.updated_on
    FROM payment_records p
    JOIN `storm-wall-185017.mongo_sureos_silver_health.order_flat` o ON o.orderid = p.order_ref
  ),
  journey_attempts AS (
    SELECT proposalid, MIN(created_on) AS initiated_at, COUNT(*) AS matched_attempts
    FROM attempt_proposals
    CROSS JOIN settings
    GROUP BY proposalid
    HAVING MIN(created_on) >= ANY_VALUE(settings.cohort_start)
       AND MIN(created_on) < ANY_VALUE(settings.cohort_end)
  ),
  proposal_snapshots AS (
    SELECT s.proposalid, s.proposalnumber AS proposal_number,
      s.updatedon AS proposal_updated_at, s.stage AS current_stage, s.status AS current_status
    FROM `storm-wall-185017.mongo_sureos_silver_health.proposal_flat` s
    JOIN journey_attempts j ON j.proposalid = s.proposalid
    CROSS JOIN settings
    WHERE s.updatedon >= TIMESTAMP_SUB(cohort_start, INTERVAL 365 DAY)
      AND s.updatedon < CURRENT_TIMESTAMP()
    QUALIFY ROW_NUMBER() OVER (
      PARTITION BY s.proposalid ORDER BY s.updatedon DESC, s._silver_updated_at DESC, s._id DESC
    ) = 1
  ),
  journey_keys AS (
    SELECT j.proposalid, j.initiated_at, s.proposal_number
    FROM journey_attempts j LEFT JOIN proposal_snapshots s USING (proposalid)
  ),
  policy_records AS (
    SELECT p.proposalid AS pol_proposalid,
      p.metadata_proposal_number AS pol_meta_proposal_number,
      p.proposaldata_previous_proposal_id AS pol_prev_proposal_id,
      SAFE.TIMESTAMP(p.createdon) AS pol_created
    FROM `storm-wall-185017.mongo_sureos_silver_health.policy_header_flat` p
    CROSS JOIN settings
    WHERE p.updatedon <= observation_end
      AND NULLIF(p.policynumber, '') IS NOT NULL
      AND SAFE.TIMESTAMP(p.createdon) IS NOT NULL
  ),
  policy_evidence AS (
    SELECT k.proposalid,
      MIN(q.pol_created) AS first_policy_ever,
      MIN(IF(q.pol_created BETWEEN k.initiated_at AND settings.observation_end,
        q.pol_created, NULL)) AS first_policy_in_window
    FROM journey_keys k
    LEFT JOIN policy_records q
      ON (q.pol_proposalid = k.proposalid
        OR q.pol_meta_proposal_number = k.proposal_number
        OR q.pol_prev_proposal_id = k.proposalid)
    CROSS JOIN settings
    GROUP BY k.proposalid
  ),
  version_states AS (
    SELECT v.proposalid,
      MIN(IF(v.stage = 'policy_created', SAFE.TIMESTAMP(v.createdon), NULL)) AS policy_created_stage_at
    FROM `storm-wall-185017.mongo_sureos_silver_health.proposal_versions_flat` v
    JOIN journey_attempts j ON j.proposalid = v.proposalid
    CROSS JOIN settings
    WHERE v.updatedon >= TIMESTAMP_SUB(cohort_start, INTERVAL 400 DAY)
      AND v.updatedon < CURRENT_TIMESTAMP()
      AND NULLIF(v.proposalid, '') IS NOT NULL
    GROUP BY v.proposalid
  ),
  journey_instances AS (
    SELECT k.proposalid, k.proposal_number, k.initiated_at,
      pe.first_policy_in_window,
      IF(IFNULL(pe.first_policy_ever, TIMESTAMP '9999-12-31') < k.initiated_at
        OR IFNULL(v.policy_created_stage_at, TIMESTAMP '9999-12-31') < k.initiated_at,
        TRUE, FALSE) AS pre_existing_issuance
    FROM journey_keys k
    LEFT JOIN policy_evidence pe USING (proposalid)
    LEFT JOIN version_states v USING (proposalid)
  )

-- Statement 3: TELEMER/STP eligibility vs ledger-classified freshness and issuance.
SELECT COALESCE(d.eligibility_status_f, 'not_in_dim') AS eligibility,
  COUNT(*) AS journeys,
  COUNTIF(NOT j.pre_existing_issuance) AS fresh_by_ledger,
  COUNTIF(NOT j.pre_existing_issuance AND j.first_policy_in_window IS NOT NULL) AS fresh_issued,
  COUNTIF(NOT j.pre_existing_issuance AND j.first_policy_in_window IS NULL) AS fresh_not_issued
FROM journey_instances j
LEFT JOIN `storm-wall-185017.health_gold.health_risk_assessment_proposal_dim` d ON d.proposalid = j.proposalid
CROSS JOIN settings
GROUP BY 1 ORDER BY journeys DESC;
WITH
  settings AS (
    SELECT
      TIMESTAMP('2026-11-19 10:00:00+05:30') AS cohort_start,
      TIMESTAMP('2026-11-19 12:00:00+05:30') AS cohort_end,
      TIMESTAMP('2026-12-04 10:00:00+05:30') AS observation_end,
      168 AS illustrative_sla_hours
  ),
  payment_records AS (
    SELECT id AS payment_attempt_id, client_reference_id AS order_ref,
      status, payment_on, amount, created_on, updated_on
    FROM `storm-wall-185017.payinservice_silver.payment`
    CROSS JOIN settings
    WHERE updated_on >= cohort_start AND updated_on < CURRENT_TIMESTAMP()
      AND created_on >= cohort_start AND created_on < observation_end
      AND lob = 'health'
      AND NULLIF(client_reference_id, '') IS NOT NULL
    QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY updated_on DESC, _silver_updated_at DESC) = 1
  ),
  attempt_proposals AS (
    SELECT p.payment_attempt_id, p.order_ref, o.proposalid,
      p.status, p.payment_on, p.amount, p.created_on, p.updated_on
    FROM payment_records p
    JOIN `storm-wall-185017.mongo_sureos_silver_health.order_flat` o ON o.orderid = p.order_ref
  ),
  journey_attempts AS (
    SELECT proposalid, MIN(created_on) AS initiated_at, COUNT(*) AS matched_attempts
    FROM attempt_proposals
    CROSS JOIN settings
    GROUP BY proposalid
    HAVING MIN(created_on) >= ANY_VALUE(settings.cohort_start)
       AND MIN(created_on) < ANY_VALUE(settings.cohort_end)
  ),
  proposal_snapshots AS (
    SELECT s.proposalid, s.proposalnumber AS proposal_number,
      s.updatedon AS proposal_updated_at, s.stage AS current_stage, s.status AS current_status
    FROM `storm-wall-185017.mongo_sureos_silver_health.proposal_flat` s
    JOIN journey_attempts j ON j.proposalid = s.proposalid
    CROSS JOIN settings
    WHERE s.updatedon >= TIMESTAMP_SUB(cohort_start, INTERVAL 365 DAY)
      AND s.updatedon < CURRENT_TIMESTAMP()
    QUALIFY ROW_NUMBER() OVER (
      PARTITION BY s.proposalid ORDER BY s.updatedon DESC, s._silver_updated_at DESC, s._id DESC
    ) = 1
  ),
  journey_keys AS (
    SELECT j.proposalid, j.initiated_at, s.proposal_number
    FROM journey_attempts j LEFT JOIN proposal_snapshots s USING (proposalid)
  ),
  policy_records AS (
    SELECT p.proposalid AS pol_proposalid,
      p.metadata_proposal_number AS pol_meta_proposal_number,
      p.proposaldata_previous_proposal_id AS pol_prev_proposal_id,
      SAFE.TIMESTAMP(p.createdon) AS pol_created
    FROM `storm-wall-185017.mongo_sureos_silver_health.policy_header_flat` p
    CROSS JOIN settings
    WHERE p.updatedon <= observation_end
      AND NULLIF(p.policynumber, '') IS NOT NULL
      AND SAFE.TIMESTAMP(p.createdon) IS NOT NULL
  ),
  policy_evidence AS (
    SELECT k.proposalid,
      MIN(q.pol_created) AS first_policy_ever,
      MIN(IF(q.pol_created BETWEEN k.initiated_at AND settings.observation_end,
        q.pol_created, NULL)) AS first_policy_in_window
    FROM journey_keys k
    LEFT JOIN policy_records q
      ON (q.pol_proposalid = k.proposalid
        OR q.pol_meta_proposal_number = k.proposal_number
        OR q.pol_prev_proposal_id = k.proposalid)
    CROSS JOIN settings
    GROUP BY k.proposalid
  ),
  version_states AS (
    SELECT v.proposalid,
      MIN(IF(v.stage = 'policy_created', SAFE.TIMESTAMP(v.createdon), NULL)) AS policy_created_stage_at
    FROM `storm-wall-185017.mongo_sureos_silver_health.proposal_versions_flat` v
    JOIN journey_attempts j ON j.proposalid = v.proposalid
    CROSS JOIN settings
    WHERE v.updatedon >= TIMESTAMP_SUB(cohort_start, INTERVAL 400 DAY)
      AND v.updatedon < CURRENT_TIMESTAMP()
      AND NULLIF(v.proposalid, '') IS NOT NULL
    GROUP BY v.proposalid
  ),
  journey_instances AS (
    SELECT k.proposalid, k.proposal_number, k.initiated_at,
      pe.first_policy_in_window,
      IF(IFNULL(pe.first_policy_ever, TIMESTAMP '9999-12-31') < k.initiated_at
        OR IFNULL(v.policy_created_stage_at, TIMESTAMP '9999-12-31') < k.initiated_at,
        TRUE, FALSE) AS pre_existing_issuance
    FROM journey_keys k
    LEFT JOIN policy_evidence pe USING (proposalid)
    LEFT JOIN version_states v USING (proposalid)
  )

-- Statement 4: PPMC (home sample collection / diagnostics) assessment lifecycle per scoped journey.
-- Timestamps are batch-recorded (created_at identical across statuses recorded together);
-- only batch-to-batch gaps are measurable, so status ordering inside a batch is unobservable.
, per_status AS (
  SELECT j.proposalid, j.initiated_at, ra.status,
    MIN(SAFE_CAST(REPLACE(REPLACE(ra.created_at, 'T', ' '), 'Z', '') AS TIMESTAMP)) AS first_at,
    COUNT(*) AS c
  FROM journey_instances j
  JOIN `storm-wall-185017.Health.health_risk_assessment` ra ON ra.proposal_id = j.proposalid
  GROUP BY 1, 2, 3
)
SELECT
  TO_HEX(SHA256(CONCAT('<fresh per-run salt - not committed>:', j.proposalid))) AS case_hash,
  j.pre_existing_issuance,
  j.first_policy_in_window IS NOT NULL AS issued_in_window,
  j.current_stage AS stage_by_cutoff,
  j.payin_success_at IS NOT NULL AS captured,
  TIMESTAMP_DIFF(MIN(ps.first_at), j.initiated_at, SECOND) AS s1_to_first_assessment_s,
  TIMESTAMP_DIFF(MAX(ps.first_at), j.initiated_at, SECOND) AS s1_to_last_new_status_s,
  STRING_AGG(FORMAT('%s@%ds', ps.status,
      TIMESTAMP_DIFF(ps.first_at, j.initiated_at, SECOND)), ' -> ' ORDER BY ps.first_at) AS status_timeline,
  SUM(ps.c) AS rows_
FROM journey_instances j
JOIN per_status ps ON ps.proposalid = j.proposalid
GROUP BY 1, 2, 3, 4, 5
ORDER BY s1_to_first_assessment_s;
WITH
  settings AS (
    SELECT
      TIMESTAMP('2026-11-19 10:00:00+05:30') AS cohort_start,
      TIMESTAMP('2026-11-19 12:00:00+05:30') AS cohort_end,
      TIMESTAMP('2026-12-04 10:00:00+05:30') AS observation_end,
      168 AS illustrative_sla_hours
  ),
  payment_records AS (
    SELECT id AS payment_attempt_id, client_reference_id AS order_ref,
      status, payment_on, amount, created_on, updated_on
    FROM `storm-wall-185017.payinservice_silver.payment`
    CROSS JOIN settings
    WHERE updated_on >= cohort_start AND updated_on < CURRENT_TIMESTAMP()
      AND created_on >= cohort_start AND created_on < observation_end
      AND lob = 'health'
      AND NULLIF(client_reference_id, '') IS NOT NULL
    QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY updated_on DESC, _silver_updated_at DESC) = 1
  ),
  attempt_proposals AS (
    SELECT p.payment_attempt_id, p.order_ref, o.proposalid,
      p.status, p.payment_on, p.amount, p.created_on, p.updated_on
    FROM payment_records p
    JOIN `storm-wall-185017.mongo_sureos_silver_health.order_flat` o ON o.orderid = p.order_ref
  ),
  journey_attempts AS (
    SELECT proposalid, MIN(created_on) AS initiated_at, COUNT(*) AS matched_attempts
    FROM attempt_proposals
    CROSS JOIN settings
    GROUP BY proposalid
    HAVING MIN(created_on) >= ANY_VALUE(settings.cohort_start)
       AND MIN(created_on) < ANY_VALUE(settings.cohort_end)
  ),
  proposal_snapshots AS (
    SELECT s.proposalid, s.proposalnumber AS proposal_number,
      s.updatedon AS proposal_updated_at, s.stage AS current_stage, s.status AS current_status
    FROM `storm-wall-185017.mongo_sureos_silver_health.proposal_flat` s
    JOIN journey_attempts j ON j.proposalid = s.proposalid
    CROSS JOIN settings
    WHERE s.updatedon >= TIMESTAMP_SUB(cohort_start, INTERVAL 365 DAY)
      AND s.updatedon < CURRENT_TIMESTAMP()
    QUALIFY ROW_NUMBER() OVER (
      PARTITION BY s.proposalid ORDER BY s.updatedon DESC, s._silver_updated_at DESC, s._id DESC
    ) = 1
  ),
  journey_keys AS (
    SELECT j.proposalid, j.initiated_at, s.proposal_number
    FROM journey_attempts j LEFT JOIN proposal_snapshots s USING (proposalid)
  ),
  policy_records AS (
    SELECT p.proposalid AS pol_proposalid,
      p.metadata_proposal_number AS pol_meta_proposal_number,
      p.proposaldata_previous_proposal_id AS pol_prev_proposal_id,
      SAFE.TIMESTAMP(p.createdon) AS pol_created
    FROM `storm-wall-185017.mongo_sureos_silver_health.policy_header_flat` p
    CROSS JOIN settings
    WHERE p.updatedon <= observation_end
      AND NULLIF(p.policynumber, '') IS NOT NULL
      AND SAFE.TIMESTAMP(p.createdon) IS NOT NULL
  ),
  policy_evidence AS (
    SELECT k.proposalid,
      MIN(q.pol_created) AS first_policy_ever,
      MIN(IF(q.pol_created BETWEEN k.initiated_at AND settings.observation_end,
        q.pol_created, NULL)) AS first_policy_in_window
    FROM journey_keys k
    LEFT JOIN policy_records q
      ON (q.pol_proposalid = k.proposalid
        OR q.pol_meta_proposal_number = k.proposal_number
        OR q.pol_prev_proposal_id = k.proposalid)
    CROSS JOIN settings
    GROUP BY k.proposalid
  ),
  version_states AS (
    SELECT v.proposalid,
      MIN(IF(v.stage = 'policy_created', SAFE.TIMESTAMP(v.createdon), NULL)) AS policy_created_stage_at
    FROM `storm-wall-185017.mongo_sureos_silver_health.proposal_versions_flat` v
    JOIN journey_attempts j ON j.proposalid = v.proposalid
    CROSS JOIN settings
    WHERE v.updatedon >= TIMESTAMP_SUB(cohort_start, INTERVAL 400 DAY)
      AND v.updatedon < CURRENT_TIMESTAMP()
      AND NULLIF(v.proposalid, '') IS NOT NULL
    GROUP BY v.proposalid
  ),
  journey_instances AS (
    SELECT k.proposalid, k.proposal_number, k.initiated_at,
      pe.first_policy_in_window,
      IF(IFNULL(pe.first_policy_ever, TIMESTAMP '9999-12-31') < k.initiated_at
        OR IFNULL(v.policy_created_stage_at, TIMESTAMP '9999-12-31') < k.initiated_at,
        TRUE, FALSE) AS pre_existing_issuance
    FROM journey_keys k
    LEFT JOIN policy_evidence pe USING (proposalid)
    LEFT JOIN version_states v USING (proposalid)
  )

-- Statement 5: PPMC assessment category/mode breakdown with post-S1 activity.
-- NOTE: this statement needs the attempt_evidence CTE from journey_replay_ctes.sql added to the chain
-- (payin_success_at is used only for the per-journey variant of statement 4).
SELECT ra.type, COALESCE(ra.test_category, '-') AS test_category,
  COALESCE(ra.assessment_mode, '-') AS mode,
  COUNT(*) AS rows_, COUNT(DISTINCT ra.proposal_id) AS journeys,
  COUNTIF(SAFE_CAST(REPLACE(REPLACE(ra.created_at, 'T', ' '), 'Z', '') AS TIMESTAMP) >= j.initiated_at) AS rows_created_after_s1,
  COUNT(DISTINCT IF(SAFE_CAST(REPLACE(REPLACE(ra.created_at, 'T', ' '), 'Z', '') AS TIMESTAMP) >= j.initiated_at,
    ra.proposal_id, NULL)) AS journeys_with_post_s1_row
FROM journey_instances j
JOIN `storm-wall-185017.Health.health_risk_assessment` ra ON ra.proposal_id = j.proposalid
GROUP BY 1, 2, 3 ORDER BY rows_ DESC;
