# Evidence rules

## Read-only discipline

- Discovery touches only warehouse SELECTs, metadata listings and source code. **No application API calls, no writes, no webhook replay, no events.**
- **GET ≠ read-only.** Verification and details endpoints can reconcile, mutate rows, fire callbacks or recalculate state (e.g. payment `/verify`, proposal v2 GET). List every such route as a dangerous GET in §6; never use one as a passive probe.
- Record permission denials verbatim as blockers (§2); do not retry, do not work around, never store credentials.
- Bound cost: partition/date filters, explicit `--maximum_bytes_billed`, minimum projected columns.

## Evidence labeling

Three tiers, used consistently across document and draft:

1. **Verified (warehouse)** — observed in the scoped replay (counts, timestamps, status values).
2. **Code-level candidate** — pinned-commit file/route/DTO evidence; deployment, contract and cohort usage still unverified.
3. **Placeholder/gap** — `null`, "not verified", "unresolved"; stays visible in artifacts.

- Never assert physical lineage from names. Warehouse alias + matching ORM table name is a candidate, not proof; the connector, catalog/URL and native DB/schema/table must be verified or left a gap.
- Latest snapshot semantics: warehouse rows are the latest version by cutoff, not point-in-time; a proposal/fact `timeline` map holds latest state-entry times, not a complete event history. Say so wherever timings are reported.
- Distinguish the application's own terminal-status classification from the customer-promise terminal definition; do not reuse one for the other.

## Measurement rules

- **Missing ≠ failure; pending ≠ terminal; `n=0` = no timestamp evidence, not zero duration.** `0s` is whole-second rounding, never proof of instant execution.
- Negative-order pairs are excluded from percentiles at full timestamp precision, even when the whole-second diff renders `0`; flag them per case (`negative_order_interval_ids`) and keep the aggregate counts auditable: `valid + missing_end + negative_order == starting_cases`.
- Percentiles: **p50 headline, p95 secondary** (matches the review-threshold convention), p80/p90/p99 in tables. **Mean is forbidden** — heavy tails (exemplar p99 ≈ 194,000s) inflate means and misrepresent typical edges. For n < 30 compute exact percentiles locally and label them descriptive-only, never an SLA.
- Observed percentiles are **not commitments**. Any overall deadline is illustrative until Journey Manager approval; per-step and **separate compensation-arm** deadlines are set by the manager; retries never reset the original deadline.

## Promise rules

- The promise is **disjunctive**: fulfilment arm(s) OR compensation arm. A compensation arm (e.g. refund) is an alternative fulfilment, not an exception to discard.
- The compensation arm closes only on its own evidence record (e.g. `refunded`) **and amount coverage of the full captured value**; settlement to the customer is a further, explicitly-unverified gap.
- **No-capture caveat:** absence of recorded success is not proof no value moved (exemplar: one case had a refunded record with no recorded success). Classify money-moved-without-recorded-capture separately and require review.
- Breach condition: captured value + confirmed no-fulfilment disposition + compensation failed/stuck/partial/absent. Keep at-risk/breach classes in outputs even when their count is zero.
- One failed attempt is not a terminal journey outcome; multiple attempts per journey key are normal.

## Privacy rules

- Per-case artifacts carry no names, phones, emails, policy numbers or raw business keys — only a per-run salted SHA256 of the journey key plus derived timings/statuses. Choose a fresh salt per run, never write it into artifacts or logs, and treat hashes as **re-identifiable, restricted-access** data.
- Monetary amounts per pseudonymous case are sensitive: include only when required (amount-coverage checks) and mark the file accordingly.
- Never copy provider raw responses, credentials or free-text PII into artifacts; do not run open-ended `SELECT *`.
