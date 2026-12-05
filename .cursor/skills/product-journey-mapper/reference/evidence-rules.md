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

Graph nodes carry one of four **evidence classes**, stated in the document and the draft:

1. **Verified** — warehouse milestone observed in the replay (e.g. payin success, policy ledger record).
2. **Validated-for-sample** — joined and measured on the cohort with stated caveats (e.g. a gold dim covering 62 of 112 journeys; an event table with batch-recorded timestamps).
3. **Candidate** — exists in catalog/vocabulary but zero-in-cohort or unjoinable today (e.g. a KYC table whose legacy key space has zero overlap with current IDs). **Draw candidate nodes visibly with their gap; omitting a known step is not honest labeling.**
4. **Unverified** — plausible from names only; treated as a gap everywhere.

- Never assert physical lineage from names. Warehouse alias + matching ORM table name is a candidate, not proof; the connector, catalog/URL and native DB/schema/table must be verified or left a gap.
- Latest snapshot semantics: warehouse rows are the latest version by cutoff, not point-in-time; a proposal/fact `timeline` map holds latest state-entry times, not a complete event history. Say so wherever timings are reported.
- Distinguish the application's own terminal-status classification from the customer-promise terminal definition; do not reuse one for the other.

## State-machine and sidecar rules

- **A state machine that writes nothing after the journey anchor is not evidence of inactivity** — it is evidence the state moved elsewhere. Probe the write window; when silent, hunt sidecar surfaces (`*_dim`, gold/reporting layers, `*_history`, event streams) keyed on the journey key and document both the silence and the sidecars.
- **Key-space compatibility before any join:** compare ID formats and count overlap with cohort keys first. Zero overlap means "unjoinable/legacy surface — activation gate", never "no activity".
- **Batch-written timestamps:** rows sharing one `created_at` across many statuses make within-batch ordering unobservable; only batch-to-batch gaps are measurable. State this wherever such timestamps are reported; the evidence stays descriptive.

## Measurement rules

- **Missing ≠ failure; pending ≠ terminal; `n=0` = no timestamp evidence, not zero duration.** `0s` is whole-second rounding, never proof of instant execution.
- Negative-order pairs are excluded from percentiles at full timestamp precision, even when the whole-second diff renders `0`; flag them per case (`negative_order_interval_ids`) and keep the aggregate counts auditable: `valid + missing_end + negative_order == starting_cases`.
- Percentiles: **p50 headline, p95 secondary** (matches the review-threshold convention), p80/p90/p99 in tables. **Mean is forbidden** — heavy tails (exemplar p99 ≈ 194,000s) inflate means and misrepresent typical edges. For n < 30 compute exact percentiles locally and label them descriptive-only, never an SLA.
- **Edge labels have exactly three legal forms:** timed `p50 X (p95 Y, n=Z)` backed by a results file; **count-labelled** (observed counts from evidence, no percentile claim — for layers whose cohort evidence is too small to quantify); or an explicit no-evidence marker. Never invent timings; if timings are needed, extend the results files first and re-validate.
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
