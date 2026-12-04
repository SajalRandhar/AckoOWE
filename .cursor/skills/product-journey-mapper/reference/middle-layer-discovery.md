# Middle-layer discovery — why first-draft graphs miss nodes, and the mandatory second pass

Written after the health payment → policy mapping (Dec 2026): the validated v1 graph
(13 nodes, 14 edges) covered payin capture → issuance/refund/breach correctly, but omitted
the entire underwriting middle between money capture and policy issuance — KYC, tele-mer
eligibility, PPMC home test / lab test, re-proposal, post-payment rejection/withdrawal.
The user flagged it; a second discovery pass found every missing node in two tables that the
original catalog searches had never surfaced. This file records why, what was fixed, and the
checklist every future journey must run before its graph is called complete.

## Root causes (generalized — they recur in any domain)

1. **Catalog searches scoped to the money path.** The original searches named
   payment/refund/order/proposal/policy/issuance concepts. The missing layers live in a
   different vocabulary owned by different teams: underwriting, eligibility, medical
   evaluation, diagnostics, KYC/verification, risk assessment, call/support tasks. If a
   concept is never searched, it is never classified as a candidate, and it cannot appear
   on the graph.
2. **Single-state-machine assumption.** The graph treated the primary stage machine
   (`proposal_versions_flat`-style) as the journey's state carrier. Its vocabulary listed the
   middle states (`MEDICAL_EVALUATION_REQUIRED`, `re-proposed`, `withdrawn`, `rejected`), so
   v1 drew them "from vocabulary" with no-evidence markers — but the machine wrote **zero**
   rows after the payment anchor: it goes silent once money starts moving. The real
   post-capture state lived in sidecar tables (a gold dim and a medical-assessment event
   table) keyed on the same journey key.
3. **No forced enumeration of the steps between capture and fulfilment.** Step 0 collected
   S1 and the promise-met end states, but nothing required the question "what must
   operationally happen between captured money and a fulfilled promise?" — KYC? tele-mer?
   lab tests? approval gates? Discovery followed the data it already had instead of walking
   the customer's process end to end.
4. **ID-space blindness for legacy bridges.** KYC and legacy proposal tables existed but key
   on a 12-digit legacy proposal-number space with **zero overlap** against the current
   UUID/16-digit space. Without an explicit overlap probe, those tables are either silently
   dropped or joined and misread as "no KYC activity" — both wrong; the truth is "KYC is
   unobservable for the current ID space".
5. **Small-n evidence defaulted to omission.** Only 4 journeys had post-S1 medical-assessment
   activity — too few for percentiles. The v1 instinct was to omit the nodes; the correct
   treatment is to draw them with count labels and explicit descriptive-only caveats.

## Fixes (now mandatory steps in the skill)

- **Discovery pass 2 — middle-layer vocabulary sweep.** After the money-path pass, re-search
  the catalog with fulfilment-middle vocabulary: underwriting, eligibility, straight-through,
  tele-mer/telemedical, medical evaluation, risk assessment, home test, lab test, diagnostics,
  sample collection, KYC/CKYC/verification, screening, approval, nomination, call task,
  scheduler. Classify everything found like any other candidate; add it to
  `candidate_tables.json` / `candidate_classification.csv` with a reason.
- **Silent-state-machine probe.** For the primary state machine, count stage writes before
  vs after the journey anchor. If post-anchor writes are zero, say so explicitly in the doc
  and hunt sidecars: `*_dim`, gold/reporting layers, `*_history`, event/log streams, and
  product-schema tables keyed on the same journey key. A silent machine is evidence the
  state moved elsewhere — not that nothing happened.
- **Key-space compatibility probe before any join.** For every candidate bridge table,
  compare ID formats and run an overlap count against the cohort keys before trusting any
  join. Report 0-overlap honestly as an unjoinable/legacy surface (activation gate), never
  as "no activity".
- **Node evidence classes.** Every graph node carries one of: **verified** (warehouse
  milestone in the replay), **validated-for-sample** (joined and measured on the cohort,
  with caveats), **candidate** (exists in vocabulary/catalog but zero-in-cohort or unjoinable
  today), **unverified**. Draw candidates as visible candidate nodes with their gap stated —
  omission is not the honest form.
- **Count-labelled edges.** An edge label is one of: timed `p50 X (p95 Y, n=Z)` that exists
  in the results files; **count-labelled** (observed branch counts from evidence, no
  percentile claim — for n too small to quantify); or an explicit no-evidence marker. Never
  invent timings to make an edge look complete; if timings are truly needed, extend the
  results files first and let the validator re-check.
- **Batch-timestamp caveat.** Event tables whose rows share one `created_at` across many
  statuses (batch writes) make within-batch ordering unobservable — only batch-to-batch gaps
  are measurable. State this wherever such timestamps are reported; such evidence stays
  descriptive, never SLA-grade.
- **Supplementary layer artifacts.** When a middle layer is measured, ship
  `<layer>_layer.sql` (executed statements on the shared CTE chain) and
  `<layer>_layer_results.json` (aggregates + per-journey rows, same privacy rules), extend
  `journey_replay_ctes.sql` with the layer's CTEs as comments, and reference the results file
  from the document — the validator fails an unreferenced results file.

## Bug log (encountered and fixed; keep for future replays)

| # | Bug | Symptom | Fix |
|---|---|---|---|
| 1 | Catalog search scope | middle-layer tables absent from the 255-candidate inventory | mandatory pass-2 vocabulary sweep (above) |
| 2 | `QUALIFY` mixed with a bare aggregate SELECT | "PARTITION BY expression references … neither grouped nor aggregated" | wrap the dedupe-by-key in a subquery; aggregate in the outer query |
| 3 | `USING (col)` after earlier joins | "Column … in USING clause is ambiguous on left side of join" | explicit `ON a.col = j.col` join conditions everywhere |
| 4 | settings columns without `CROSS JOIN settings` | invalidQuery on any statement touching the settings CTE | every statement that references settings does `CROSS JOIN settings`; `ANY_VALUE(settings.col)` inside HAVING |
| 5 | ISO-string timestamps parsed with `SAFE.PARSE_TIMESTAMP('%FT%E*TZ', …)` | silently returns NULL for every row | `SAFE_CAST(REPLACE(REPLACE(x, 'T', ' '), 'Z', '') AS TIMESTAMP)` |
| 6 | One failing statement discards sibling call results in the same program | expensive sibling queries' results lost on a sibling's dry-run error | one statement per call (or fix-forward before combining); never batch an unverified statement with a costly one |
| 7 | Validator timing contract vs new edges | any new `p50 X (p95 Y, n=Z)` label must exist in results files | count-labelled edges; extend results files first when timings are required |
| 8 | Mermaid dashed-edge entity escaping in HTML | `-.&gt;` (renders `-.>`) → "Syntax error in text" bomb | write `-.-&gt;` (renders `-.->`); always verify the render and console before shipping |
| 9 | Edit clobber of a section heading during a block insert | a bold paragraph heading was consumed and its text merged into the inserted block | grep required headings/phrases after every structural edit; validator catches the counted rows but not every heading |
| 10 | Legacy-vs-current ID space | joins return 0 rows and read as "no activity" | overlap probe first; classify `lineage_upstream`/`unresolved_candidate`; report the gap, don't infer absence |

## Pre-completion checklist (run before calling any journey graph complete)

- [ ] Pass-2 catalog searches executed with middle-layer vocabulary; all hits classified.
- [ ] The operational steps between capture and each fulfilment terminal enumerated with the
      user (KYC? verification? medical/underwriting? approvals? scheduling?).
- [ ] State-machine write-window probe done (pre-anchor vs post-anchor writes); silent
      machines documented and sidecars hunted.
- [ ] Key-space overlap probed for every legacy/bridge table before joining.
- [ ] Every node carries an evidence class; candidate nodes are drawn, not omitted.
- [ ] Every edge is timed (results-backed), count-labelled (evidence-backed), or carries an
      explicit no-evidence marker; no invented numbers.
- [ ] Batch-timestamp caveats stated where applicable; small-n branches marked descriptive-only.
- [ ] Supplementary layer results file(s) written and referenced from the document.
- [ ] Validator green after every structural edit.
