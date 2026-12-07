-- OWE · Proof that the motor policy document reached the customer
-- ------------------------------------------------------------------
-- Findings (2026-12-05, metadata + aggregate-only queries, no customer rows read):
--   tpd  = stream_ingestion_prod_silver.acko_central_tpd_communication_history
--          ~101 GB, partitioned DAY on _silver_updated_at. One row per provider EVENT
--          (request_id unique per row): Send / Delivery / Open / Click / Bounce.
--          Has lob, journey, message_type. Motor policy document email:
--          lob='auto' AND journey='policy' AND message_type='transactional' AND channel='email'
--          (4 Dec silver day: 3,267 Send, 1,541 Delivery, 4,198 Open, 214 Bounce).
--          updated_on / created_on are STRING 'YYYY-MM-DDTHH:MM:SS.ffffff+05:30'.
--          Silver lag vs event time: p50 ≈ 3.6 days on settled partitions, up to ~64 days.
--          failure_cause is empty on Bounce rows. ~38% of rows have no user_id.
--   sureos = mongo_sureos_silver.communication_history
--          ~3.8 TB, 1.3 B rows, partitioned DAY on updated_on. One row per MESSAGE with its
--          LATEST status (SENT_TO_PROVIDER → SENT → DELIVERED → READ, or NOT_DELIVERED,
--          HARD_BOUNCE, SOFT_BOUNCE, COMPLAINT). Channels: WHATSAPP, SMS, EMAIL, PUSH, CALL.
--          No lob/journey columns (template lives in communication_data — a heavy column; avoid).
--          Silver lag ≈ 1–6 h. ~3.8 M outbound messages/day.
--   Join:  no shared message id (0 / 58,191 tpd request_ids matched sureos downstream_request_id,
--          history_id or _id). Link to a customer journey by user_id + time window after issuance.
--
-- Partition rules used below
--   * Both partition columns are ≥ the event time (silver load time / last status update),
--     so `partition_col >= window_start` is a SAFE lower bound for pruning. Never put an
--     upper bound on the partition column for "events up to now".
--   * Select narrow columns only. Never select content_data, rendered_body_response,
--     communication_data, enriched_communication_data or metadata.
--   * Always run with --maximum_bytes_billed (the adapter sets 5 GB).

-- @param window_start TIMESTAMP  start of the issuance window being reconciled
-- @param user_ids     ARRAY<STRING>  customers whose policy was issued in the window (from Policy DB)

-- 1) Email events for the motor policy document (delivery / bounce / open proof)
SELECT
  user_id,
  status                                                         AS provider_status,   -- Send | Delivery | Open | Click | Bounce
  SAFE.PARSE_TIMESTAMP('%Y-%m-%dT%H:%M:%E*S%Ez', updated_on)     AS event_ts,
  _silver_updated_at                                             AS landed_ts,
  CASE status WHEN 'Send' THEN 'document.sent' WHEN 'Delivery' THEN 'document.delivered'
              WHEN 'Open' THEN 'document.opened' WHEN 'Click' THEN 'document.opened'
              WHEN 'Bounce' THEN 'document.bounced' END          AS owe_state
FROM `storm-wall-185017.stream_ingestion_prod_silver.acko_central_tpd_communication_history`
WHERE _silver_updated_at >= @window_start                        -- partition pruning (safe lower bound)
  AND lob = 'auto' AND journey = 'policy' AND message_type = 'transactional' AND channel = 'email'
  AND SAFE.PARSE_TIMESTAMP('%Y-%m-%dT%H:%M:%E*S%Ez', updated_on) >= @window_start
  AND user_id IN UNNEST(@user_ids);

-- 2) Any-channel send status for the same customers (WhatsApp / SMS / email), latest status per message
SELECT
  user_id, channel, sent_by AS provider, status, sent_on, updated_on,
  failure_reason,
  CASE WHEN status IN ('SENT_TO_PROVIDER', 'SENT') THEN 'document.sent'
       WHEN status IN ('DELIVERED', 'READ') THEN 'document.delivered'
       WHEN status IN ('NOT_DELIVERED', 'HARD_BOUNCE', 'SOFT_BOUNCE', 'COMPLAINT') THEN 'document.bounced' END AS owe_state
FROM `storm-wall-185017.mongo_sureos_silver.communication_history`
WHERE updated_on >= @window_start                                -- partition pruning (updated_on ≥ sent_on)
  AND direction = 'OUTBOUND' AND channel IN ('EMAIL', 'WHATSAPP', 'SMS')
  AND sent_on >= @window_start
  AND user_id IN UNNEST(@user_ids);

-- 3) Source freshness watermark (cheap: partition-pruned, one narrow column)
SELECT 'tpd' AS source, MAX(SAFE.PARSE_TIMESTAMP('%Y-%m-%dT%H:%M:%E*S%Ez', updated_on)) AS watermark
FROM `storm-wall-185017.stream_ingestion_prod_silver.acko_central_tpd_communication_history`
WHERE _silver_updated_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 1 DAY) AND lob = 'auto' AND journey = 'policy'
UNION ALL
SELECT 'sureos', MAX(updated_on)
FROM `storm-wall-185017.mongo_sureos_silver.communication_history`
WHERE updated_on >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 1 DAY) AND direction = 'OUTBOUND';
