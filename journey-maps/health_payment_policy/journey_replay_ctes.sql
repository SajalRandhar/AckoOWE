-- GoogleSQL, storm-wall-185017, asia-south1. Read-only aggregate replay.
-- Journey: customer payment for a health policy -> policy issued (or refund processed).
-- Sample: ALL retail health journeys whose FIRST customer payin attempt (S1) was created in
-- the two-hour window below, observed through 2026-12-04 10:00 IST (15 days after cohort start).
-- S1 is the payinservice payment.created_on of the earliest attempt (a creation-time proxy;
-- the SureOS proposal history records no reliable payment-initiation state entry for retail buys).
-- Journey key: proposalid. Attempt key: payinservice payment.id.
-- Attempts: payinservice_silver.payment (lob = 'health', all channels), joined via
-- client_reference_id = order_flat.orderid -> order_flat.proposalid. Payins with no SureOS order
-- row are out of scope and disclosed as a linkage gap (measured over the observation window).
-- Scope split (data-driven): journeys whose policy already existed BEFORE S1 (policy ledger by
-- any key, or a policy_created stage version entry) are payments on already-issued policies
-- (renewal / instalment); they are reported separately and kept out of the promise denominators.
-- Issuance proof (S0): mongo_sureos_silver_health.policy_header_flat, first record in
-- [S1, observation_end] matched by ANY of proposalid, metadata_proposal_number =
-- proposal_flat.proposalnumber, or proposaldata_previous_proposal_id = proposalid (union covers
-- the re-proposal successor flow; measured match paths reported per case).
-- Corroboration: AnalyticsCommon.abr_health_retail_payment_issuance (analytics derivation joining
-- payment and issuance on proposalnumber). Caveat: derived from the same upstream systems, so it
-- corroborates completeness, not full independence. No policy-number/pas_policy_id JSON path
-- exists on health proposal snapshots (verified 0 rows).
-- Compensation evidence: payinservice_silver.refund joined by payment_id (settlement to the
-- customer's bank is NOT observable in the warehouse).
-- Cost guard: payment scans partition-filtered on updated_on >= cohort_start; order_flat has no
-- usable partition filter for this join and is scanned whole per query; policy_header_flat and the
-- ABR table are small unpartitioned tables scanned whole; proposal/version history partition
-- windows are widened (365/400 days) because proposals can predate S1 by months.
WITH
  settings AS (
    SELECT
      TIMESTAMP('2026-11-19 10:00:00+05:30') AS cohort_start,
      TIMESTAMP('2026-11-19 12:00:00+05:30') AS cohort_end,
      TIMESTAMP('2026-12-04 10:00:00+05:30') AS observation_end,
      168 AS illustrative_sla_hours
  ),
  -- Customer payment attempts: latest warehouse version per payin id.
  -- Attempt window covers the cohort (S1) plus retries through the observation cutoff.
  payment_records AS (
    SELECT
      id AS payment_attempt_id,
      client_reference_id AS order_ref,
      status,
      payment_on,
      amount,
      created_on,
      updated_on
    FROM `storm-wall-185017.payinservice_silver.payment`
    CROSS JOIN settings
    WHERE updated_on >= cohort_start AND updated_on < CURRENT_TIMESTAMP()
      AND created_on >= cohort_start AND created_on < observation_end
      AND lob = 'health'
      AND NULLIF(client_reference_id, '') IS NOT NULL
    QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY updated_on DESC, _silver_updated_at DESC) = 1
  ),
  -- Attempt -> order -> proposal linkage (payin client_reference_id = SureOS order id).
  attempt_proposals AS (
    SELECT
      p.payment_attempt_id,
      p.order_ref,
      o.proposalid,
      p.status,
      p.payment_on,
      p.amount,
      p.created_on,
      p.updated_on
    FROM payment_records p
    JOIN `storm-wall-185017.mongo_sureos_silver_health.order_flat` o
      ON o.orderid = p.order_ref
  ),
  -- Journey key: the SureOS proposal behind the order. S1 = earliest attempt creation.
  journey_attempts AS (
    SELECT proposalid, MIN(created_on) AS initiated_at, COUNT(*) AS matched_attempts
    FROM attempt_proposals
    CROSS JOIN settings
    GROUP BY proposalid
    HAVING MIN(created_on) >= ANY_VALUE(settings.cohort_start)
       AND MIN(created_on) < ANY_VALUE(settings.cohort_end)
  ),
  attempt_evidence AS (
    SELECT
      p.proposalid,
      COUNT(p.payment_attempt_id) AS matched_attempts,
      COUNTIF(p.updated_on <= settings.observation_end AND p.status = 'pending') AS pending_attempts,
      COUNTIF(p.updated_on <= settings.observation_end AND p.status = 'failure') AS failed_attempts,
      COUNTIF(p.updated_on <= settings.observation_end
        AND p.status NOT IN ('pending', 'failure', 'success')) AS other_attempts,
      MIN(IF(p.status = 'success' AND p.payment_on IS NOT NULL
        AND p.payment_on <= settings.observation_end, p.payment_on, NULL)) AS payin_success_at,
      MIN(p.created_on) AS first_attempt_created_at
    FROM attempt_proposals p
    CROSS JOIN settings
    GROUP BY p.proposalid
  ),
  -- Latest proposal snapshot per journey key; createdon strings are UTC. The 365-day update
  -- window keeps proposals that sat idle (saved quotes) for months before the payin.
  proposal_snapshots AS (
    SELECT
      s.proposalid,
      s.proposalnumber AS proposal_number,
      s.key AS proposal_key,
      SAFE.TIMESTAMP(s.createdon) AS proposal_created_at,
      s.updatedon AS proposal_updated_at,
      s.stage AS current_stage,
      s.status AS current_status,
      JSON_VALUE(s.proposaldata, '$.manual_refund_status') AS manual_refund_status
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
    SELECT
      j.proposalid,
      j.initiated_at,
      s.proposal_number,
      s.proposal_key,
      s.proposal_created_at,
      s.proposal_updated_at,
      s.current_stage,
      s.current_status,
      s.manual_refund_status
    FROM journey_attempts j
    LEFT JOIN proposal_snapshots s USING (proposalid)
  ),
  -- Policy ledger rows with their three linkage keys (one row per policy record).
  policy_records AS (
    SELECT
      p.proposalid AS pol_proposalid,
      p.metadata_proposal_number AS pol_meta_proposal_number,
      p.proposaldata_previous_proposal_id AS pol_prev_proposal_id,
      SAFE.TIMESTAMP(p.createdon) AS pol_created
    FROM `storm-wall-185017.mongo_sureos_silver_health.policy_header_flat` p
    CROSS JOIN settings
    WHERE p.updatedon <= observation_end
      AND NULLIF(p.policynumber, '') IS NOT NULL
      AND SAFE.TIMESTAMP(p.createdon) IS NOT NULL
  ),
  -- Issuance evidence per journey: first policy record EVER (pre-existing-issuance test) and
  -- first record in [S1, cutoff] (S0 proof), across the three-key union.
  policy_evidence AS (
    SELECT
      k.proposalid,
      MIN(q.pol_created) AS first_policy_ever,
      MIN(IF(q.pol_created BETWEEN k.initiated_at AND settings.observation_end,
        q.pol_created, NULL)) AS first_policy_in_window,
      COUNTIF(q.pol_created BETWEEN k.initiated_at AND settings.observation_end) AS policy_rows_in_window,
      STRING_AGG(DISTINCT
        IF(q.pol_proposalid = k.proposalid, 'proposalid', '')
        || IF(q.pol_meta_proposal_number = k.proposal_number, '|meta_proposal_number', '')
        || IF(q.pol_prev_proposal_id = k.proposalid, '|prev_proposal_id', ''), ';') AS policy_match_paths
    FROM journey_keys k
    LEFT JOIN policy_records q
      ON (q.pol_proposalid = k.proposalid
        OR q.pol_meta_proposal_number = k.proposal_number
        OR q.pol_prev_proposal_id = k.proposalid)
    CROSS JOIN settings
    GROUP BY k.proposalid
  ),
  -- First-entry timestamp per state from the version history (point-in-time rows,
  -- cutoff-guarded later). New business records status='created' only; the stage carries the
  -- state machine. The 400-day window keeps old proposals' original issuance entries so the
  -- pre-existing-issuance test does not miss renewals on aged proposals.
  version_states AS (
    SELECT
      v.proposalid,
      MIN(IF(v.stage = 'policy_created', SAFE.TIMESTAMP(v.createdon), NULL)) AS policy_created_stage_at,
      MIN(IF(v.stage = 'MEDICAL_EVALUATION_REQUIRED', SAFE.TIMESTAMP(v.createdon), NULL)) AS medical_eval_at,
      MIN(IF(v.stage = 'MANDATE_PAYMENT_SUCCESSFUL', SAFE.TIMESTAMP(v.createdon), NULL)) AS mandate_payment_at,
      MIN(IF(v.stage = 're-proposed', SAFE.TIMESTAMP(v.createdon), NULL)) AS reproposed_at,
      MIN(IF(v.stage = 'rejected', SAFE.TIMESTAMP(v.createdon), NULL)) AS rejected_at,
      MIN(IF(v.stage = 'withdrawn', SAFE.TIMESTAMP(v.createdon), NULL)) AS withdrawn_at
    FROM `storm-wall-185017.mongo_sureos_silver_health.proposal_versions_flat` v
    JOIN journey_attempts j ON j.proposalid = v.proposalid
    CROSS JOIN settings
    WHERE v.updatedon >= TIMESTAMP_SUB(cohort_start, INTERVAL 400 DAY)
      AND v.updatedon < CURRENT_TIMESTAMP()
      AND NULLIF(v.proposalid, '') IS NOT NULL
    GROUP BY v.proposalid
  ),
  -- Compensation evidence: refund records joined to scoped attempts (point-in-time by cutoff).
  refund_records AS (
    SELECT
      r.id AS refund_id,
      r.payment_id,
      r.status,
      CAST(r.amount AS FLOAT64) AS amount,
      r.created_on,
      r.updated_on
    FROM `storm-wall-185017.payinservice_silver.refund` r
    CROSS JOIN settings
    WHERE r.updated_on >= cohort_start AND r.updated_on <= observation_end
      AND r.created_on >= cohort_start AND r.created_on <= observation_end
    QUALIFY ROW_NUMBER() OVER (PARTITION BY r.id ORDER BY r.updated_on DESC, r._silver_updated_at DESC) = 1
  ),
  refund_evidence AS (
    SELECT
      p.proposalid,
      COUNT(r.refund_id) AS refund_record_count,
      COUNTIF(r.status = 'refunded') AS refunded_record_count,
      MIN(r.created_on) AS first_refund_created_at,
      MAX(IF(r.status = 'refunded', r.updated_on, NULL)) AS last_refunded_updated_at,
      TO_JSON_STRING(ARRAY_AGG(DISTINCT r.status IGNORE NULLS)) AS refund_statuses
    FROM attempt_proposals p
    LEFT JOIN refund_records r ON r.payment_id = p.payment_attempt_id
    GROUP BY p.proposalid
  ),
  -- Corroboration: analytics issuance derivation keyed on proposalnumber.
  abr_evidence AS (
    SELECT
      k.proposalid,
      COUNTIF(a.issuance_ts BETWEEN k.initiated_at AND settings.observation_end) > 0 AS abr_issuance_in_window,
      MIN(IF(a.issuance_ts BETWEEN k.initiated_at AND settings.observation_end,
        a.issuance_ts, NULL)) AS abr_issuance_ts
    FROM journey_keys k
    LEFT JOIN `storm-wall-185017.AnalyticsCommon.abr_health_retail_payment_issuance` a
      ON a.proposalnumber = k.proposal_number
    CROSS JOIN settings
    GROUP BY k.proposalid
  ),
  -- Scoped journeys: one row per proposal; S1 is the first customer payin attempt.
  initiated_journeys AS (
    SELECT
      k.proposalid, k.proposal_number, k.proposal_key, k.proposal_created_at,
      k.proposal_updated_at, k.current_stage, k.current_status, k.manual_refund_status,
      k.initiated_at,
      pe.first_policy_ever, pe.first_policy_in_window, pe.policy_rows_in_window,
      pe.policy_match_paths,
      v.policy_created_stage_at, v.medical_eval_at, v.mandate_payment_at,
      v.reproposed_at, v.rejected_at, v.withdrawn_at,
      a.matched_attempts, a.pending_attempts, a.failed_attempts, a.other_attempts,
      a.payin_success_at, a.first_attempt_created_at,
      re.refund_record_count, re.refunded_record_count, re.first_refund_created_at,
      re.last_refunded_updated_at, re.refund_statuses,
      ab.abr_issuance_in_window, ab.abr_issuance_ts,
      settings.observation_end,
      TIMESTAMP_ADD(k.initiated_at, INTERVAL settings.illustrative_sla_hours HOUR) AS promise_due_at,
      -- Payments on already-issued policies: any policy record (any key) or policy_created
      -- stage entry dated BEFORE S1.
      IF(IFNULL(pe.first_policy_ever, TIMESTAMP '9999-12-31') < k.initiated_at
        OR IFNULL(v.policy_created_stage_at, TIMESTAMP '9999-12-31') < k.initiated_at,
        TRUE, FALSE) AS pre_existing_issuance
    FROM journey_keys k
    LEFT JOIN policy_evidence pe USING (proposalid)
    LEFT JOIN version_states v USING (proposalid)
    LEFT JOIN attempt_evidence a USING (proposalid)
    LEFT JOIN refund_evidence re USING (proposalid)
    LEFT JOIN abr_evidence ab USING (proposalid)
    CROSS JOIN settings
    WHERE a.matched_attempts > 0
  ),
  journey_evidence AS (
    SELECT
      j.proposalid, j.proposal_number, j.proposal_key, j.proposal_created_at, j.initiated_at,
      j.pre_existing_issuance,
      j.first_policy_ever, j.policy_match_paths, j.policy_rows_in_window,
      -- S0 proof: first policy record in [S1, cutoff]; NULL when absent.
      j.first_policy_in_window AS issue_proof_at,
      j.abr_issuance_in_window, j.abr_issuance_ts,
      -- Cutoff guard on every state timestamp: only post-S1, in-window entries count.
      IF(j.medical_eval_at BETWEEN j.initiated_at AND j.observation_end, j.medical_eval_at, NULL) AS medical_eval_at,
      IF(j.mandate_payment_at BETWEEN j.initiated_at AND j.observation_end, j.mandate_payment_at, NULL) AS mandate_payment_at,
      IF(j.reproposed_at BETWEEN j.initiated_at AND j.observation_end, j.reproposed_at, NULL) AS reproposed_at,
      IF(j.rejected_at BETWEEN j.initiated_at AND j.observation_end, j.rejected_at, NULL) AS rejected_at,
      IF(j.withdrawn_at BETWEEN j.initiated_at AND j.observation_end, j.withdrawn_at, NULL) AS withdrawn_at,
      j.matched_attempts,
      IF(j.payin_success_at BETWEEN j.initiated_at AND j.observation_end, j.payin_success_at, NULL) AS payin_success_at,
      j.pending_attempts, j.failed_attempts, j.other_attempts,
      j.refund_record_count, j.refunded_record_count,
      j.first_refund_created_at, j.last_refunded_updated_at, j.refund_statuses,
      IF(j.proposal_updated_at <= j.observation_end, j.current_stage, NULL) AS stage_observed_by_cutoff,
      IF(j.proposal_updated_at <= j.observation_end, j.current_status, NULL) AS status_observed_by_cutoff,
      j.manual_refund_status,
      j.observation_end,
      j.promise_due_at
    FROM initiated_journeys j
  ),
  journey_instances AS (
    SELECT *,
      CASE
        WHEN proposal_number IS NULL THEN 'no_snapshot_linkage_gap_unclassified'
        WHEN pre_existing_issuance THEN 'payment_on_already_issued_policy_renewal_instalment'
        WHEN issue_proof_at IS NOT NULL AND issue_proof_at <= promise_due_at
          THEN 's0_policy_issued_on_time'
        WHEN issue_proof_at IS NOT NULL THEN 's0_policy_issued_late'
        WHEN payin_success_at IS NULL AND failed_attempts = matched_attempts
          THEN 'all_recorded_attempts_failed'
        WHEN payin_success_at IS NULL THEN 'no_payin_success_evidence_by_cutoff'
        ELSE 'payin_success_no_issuance_proof_by_cutoff'
      END AS outcome
    FROM journey_evidence
  )


-- ============================================================================
-- Underwriting / medical-evaluation layer (added 2026-12-04; see
-- underwriting_layer.sql and underwriting_layer_results.json for the executed
-- statements and results). These CTEs extend the chain above when the
-- underwriting middle between S1 and S0 is in scope.
-- ============================================================================
--
-- uw_dim AS (
--   SELECT d.proposalid, d.fresh_renewal, d.eligibility_status_f, d.me_type,
--     d.final_proposal_status, d.is_reproposal,
--     CAST(d.payment_ts AS STRING) AS payment_ts,
--     CAST(d.final_proposal_status_datetime AS STRING) AS final_status_ts,
--     CAST(d.reproposed_status_datetime AS STRING) AS reproposed_ts
--   FROM `storm-wall-185017.health_gold.health_risk_assessment_proposal_dim` d
--   JOIN journey_instances j ON j.proposalid = d.proposalid
-- )
-- Coverage: 62 of 112 scoped journeys; eligibility STP 34 / TELEMER 28;
-- final disposition policy_created 54 / pending 3 / rejected 3 / withdrawn 2.
-- CAVEAT: the dim's final_proposal_status can disagree with the policy ledger
-- (13 of 25 FRESH policy_created journeys have no policy_header_flat record in
-- the observation window); treat the dim as proposal-side state only.
--
-- ppmc_status AS (
--   SELECT j.proposalid, j.initiated_at, ra.status,
--     MIN(SAFE_CAST(REPLACE(REPLACE(ra.created_at, 'T', ' '), 'Z', '') AS TIMESTAMP)) AS first_at
--   FROM journey_instances j
--   JOIN `storm-wall-185017.Health.health_risk_assessment` ra ON ra.proposal_id = j.proposalid
--   GROUP BY 1, 2, 3
-- )
-- Lifecycle: BOOKING_REQUESTED -> SCHEDULED -> (RESCHEDULE_REQUESTED|RESCHEDULED)
--   -> SAMPLE_COLLECTED -> REPORT_GENERATED -> DONE (also INIT, CANCELLED);
--   test_category HOME_TEST / LAB_TEST; vendors WELNEXT, PRIMA DIAGNOSTIC,
--   THYROCARE, LIKHITHA. 6 journeys / 85 rows; 4 journeys post-S1 (first batch
--   47,156s-196,072s after S1). Timestamps are batch-recorded, so within-batch
--   status ordering is unobservable.
