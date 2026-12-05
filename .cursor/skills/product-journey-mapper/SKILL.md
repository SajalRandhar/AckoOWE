---
name: journey-mapper
description: Journey Mapper — map any product journey end-to-end (payment-to-policy, claim settlement, renewal, onboarding, cancellation) into the standard evidence-backed artifact set: warehouse discovery with table shortlist and lineage (including the fulfilment middle: underwriting, KYC, medical evaluation, verification), code-level API/event/state inventory, disjunctive customer-promise workflow graph with per-edge and end-to-end observed SLA percentiles, stuck-state checks, downstream-agent guardrails, and an inactive machine-readable draft. Use when the user asks to map, document, or analyze a product or customer journey, its states, APIs, events, handoffs, stuck points, or step SLAs, or names a journey to map.
---

# Journey Mapper

Maps **one product journey at a time**, read-only, from a customer-visible start state to promise-met end state(s), in the fixed output format defined by [reference/output-contract.md](reference/output-contract.md). The reference exemplar is the motor mapping at this workspace root (`Motor_Payment_Policy_Journey.md` and its supporting files); match its format exactly and change only the journey-specific content. The exemplar root passes the Step 8 validator unchanged. (Skill id/directory remains `product-journey-mapper` for backward compatibility; the skill/agent name is **Journey Mapper**.)

**Invocation:** the user names the journey to map (e.g. "map the claim intimation-to-settlement journey" or invokes the skill directly with the journey as input). Step 0 collects the remaining inputs, using the question tool where choices help; anything the user cannot supply becomes an **explicit gap** in the artifacts, never a guess.

## Output contract (fixed)

Produce exactly this artifact set in the output directory (default `journey-maps/<journey-slug>/`, or wherever the user directs):

| Artifact | File |
|---|---|
| Mapping document (7 fixed sections) | `<Domain>_<Journey>_Journey.md` (PascalCase) |
| Inactive machine-readable draft | `<domain>_<journey>_draft.json` (lowercase snake) |
| Candidate tables | `candidate_tables.json` |
| Candidate classification | `candidate_classification.csv` |
| Shared replay CTEs | `journey_replay_ctes.sql` |
| Aggregate outcome rollup | `replay_original.sql` |
| Interval percentiles | `step_sla_analysis.sql` + `step_sla_results.json` |
| Per-case timings | `all_case_timings.sql` + `all_case_timings.json` |
| Promise classification | `promise_outcomes.sql` + `promise_case_classification.json` + `promise_outcomes_results.json` |
| Compensation-arm record age (when a compensation arm exists, e.g. refunds) | `<arm>_record_age.sql` + `<arm>_record_age_results.json` |
| Representative case samples (optional, support §5 examples) | `sample_cases.sql` + `sample_cases.json` |

Required sections, JSON keys and rules are fixed: [reference/output-contract.md](reference/output-contract.md).

## Step 0 — Take the journey input

Collect from the user (use the question tool for choices; anything unknown becomes an **explicit gap**, never a guess):

- Product and journey name, start state (S1) and promise-met end state(s).
- **The middle between capture and fulfilment:** the operational steps a customer/ops must pass between value capture and each fulfilment terminal (e.g. KYC, verification, tele-mer/medical evaluation, lab tests, underwriting approval, scheduling). Anything the user cannot name becomes a discovery requirement for the Step 1 middle-layer sweep — never an omission from the graph.
- **Promise arms**: each fulfilment arm (e.g. policy issued), any **compensation arm** (e.g. refund processed successfully, with its evidence definition), and the **breach condition** (captured value, no fulfilment, compensation failed/stuck/partial/absent).
- Journey key (one row per customer journey, e.g. `proposal_ekey`) and attempt/fact key.
- Cohort creation window and observation cutoff **with timezone**; any approved SLA (default: none — deadlines stay illustrative).
- Warehouse project/location and datasets to scope; repos believed to own the states.
- Output directory.

## Step 1 — Read-only discovery

- **Data access:** if the shared `acko-owe-data` MCP server is connected (probe with `server_info`), run discovery through its guarded tools (`bq_query`, `bq_search_catalog`, `bq_list_*`, `bq_describe_table`, `gh_*`) — they enforce the read-only, byte-budget and PII rules mechanically. Otherwise use local read-only `gh`/`bq` access; the same rules apply by discipline.
- Warehouse metadata search for candidate objects by name patterns from the states and promise (record the total matched count; it is a name search, not a source list). Save the scoped subset to `candidate_tables.json`.
- **Discovery pass 2 — fulfilment-middle sweep (mandatory).** Re-search the catalog with the vocabulary of the operational steps that can sit between value capture and each fulfilment terminal: underwriting, eligibility, straight-through/STP, tele-mer/telemedical, medical evaluation, risk assessment, home test/lab test/diagnostics, sample collection, KYC/CKYC/verification, screening, approval, nomination, call task/scheduling. Classify every hit like any other candidate. Rationale and the failure this prevents: [reference/middle-layer-discovery.md](reference/middle-layer-discovery.md).
- **Silent-state-machine probe:** count the primary state machine's writes before vs after the journey anchor. Zero post-anchor writes means the state moved to sidecar tables (`*_dim`, gold layers, `*_history`, event streams keyed on the journey key) — hunt them and document the silence; do not treat the machine's vocabulary as evidence of activity.
- **Key-space compatibility probe:** for every legacy/bridge table, compare ID formats and count overlap against cohort keys **before** any join. Zero overlap is reported as an unjoinable/legacy surface (activation gate), never silently converted to "no activity".
- Classify every candidate into `core_replay`, `support_candidate`, `lineage_upstream`, `telemetry_not_core`, `derived_candidate`, `unresolved_candidate` with a reason and next check → `candidate_classification.csv`. Exclude only with evidence; unresolved stays unresolved.
- Trace lineage through checked-in transform models (pinned-commit links), source→bronze→silver→product; then map warehouse tables to **native** tables via ORM entities in shallow clones at pinned commits. Never assert identity from names.
- Record the state enum(s), state-machine configs per channel/version, routes, events, and scheduled jobs that read or write the relevant rows.
- Attempt physical-source verification (ingestion/catalog listings). On `PERMISSION_DENIED`, record it verbatim as a blocker in §2 of the document; do not retry or work around.
- Evidence discipline: [reference/evidence-rules.md](reference/evidence-rules.md).

## Step 2 — States, promise, workflow graph

- Enumerate states from code configs **and** statuses actually observed in the cohort; branches are config/version-dependent — label them as such.
- **Enumerate the middle with the user:** before drawing, list the operational steps that must happen between value capture and each fulfilment terminal (KYC? verification? medical/underwriting? approvals? scheduling?) and confirm each is either evidenced, drawn as a candidate node, or recorded as a gap. Never omit a known step for lack of evidence — draw it with its evidence class: **verified** (warehouse milestone), **validated-for-sample** (measured on the cohort, caveats stated), **candidate** (vocabulary/catalog-only, zero-in-cohort or unjoinable), or **unverified**.
- Define the **disjunctive promise**: fulfilment arm(s) OR compensation arm. The compensation arm closes only on its own evidence (e.g. `refunded` record covering the full captured amount), and settlement proof is a separate, explicitly-unverified gap. Add the **no-capture caveat**: absence of recorded success is not proof no value moved — check compensation evidence before treating a journey as obligation-free. Application "terminal status" lists are not promise terminals.
- Build the mermaid flowchart: every state and branch, the breach edge (dashed), and two promise-met terminal nodes carrying the S1 end-to-end timings. In HTML renders, escape mermaid carefully (`-.-&gt;` for the dashed edge, not `-.&gt;`) and verify the rendered graph and console before shipping.

## Step 3 — Read-only replay and measurement

- Build the queries from [reference/sql-patterns.md](reference/sql-patterns.md): shared CTE prefix (`journey_replay_ctes.sql`), outcome rollup (`replay_original.sql`), interval percentiles (`step_sla_analysis.sql`), per-case timings, promise classification, and the compensation-arm record-age query.
- Run read-only with partition/date filters and an explicit `--maximum_bytes_billed` cap; never project raw identifiers or PII columns.
- Per-case files use salted hashes (`TO_HEX(SHA256(CONCAT('<salt>:', key))))`); choose a fresh salt per run, never log it, and treat hashes as re-identifiable. Keep interval labels numbered (`01 …`) so per-case `negative_order_interval_ids` map back to aggregate rows.
- Enforce interval arithmetic: for every interval row, `valid + missing_end + negative_order == starting_cases`. Negative-order pairs are excluded from percentiles at full precision even when whole-second rounding shows `0`.
- Percentiles: p50 headline, p95 secondary (threshold convention), p80/p90/p99 in tables; **mean is forbidden** (heavy tails). For n < 30 compute exact percentiles locally and mark them descriptive-only. `n=0` means **no timestamp evidence**, never zero duration.
- Promise classification must verify the compensation arm by record join **and amount coverage**, and split: met (fulfilment), met-provisional (compensation evidence, settlement unverified), open, no-capture classes, money-moved-without-recorded-capture (own class), and at-risk/breach classes (keep them even when zero).

## Step 4 — Edge timings on the graph

Label **every** edge with one of exactly three forms: a timed `p50 X (p95 Y, n=Z)` that exists in the results files; a **count-labelled** edge (observed branch counts from evidence, no percentile claim — for layers whose sample is too small to quantify, e.g. n<10); or an explicit no-evidence marker (`no … timestamps`, `anchor absent`, `none observed`). Count-labelled edges cite their counts from a results/evidence file; never invent timings to complete an edge — if timings are required, extend the results files first and re-validate. The two promise-met terminal nodes carry S1 end-to-end timings for both arms. Add the statistic rationale paragraph (why p50+p95, why not the mean, why count-labelled where evidence is thin). Then **programmatically cross-validate every number** in the graph against the results JSONs before finishing; fix mismatches. When a middle layer is measured, ship `<layer>_layer.sql` + `<layer>_layer_results.json` on the shared CTE chain and reference the results file from the document — the validator fails an unreferenced results file.

## Step 5 — Stuck-check matrix (§4)

One row per state and branch, plus: the breach row (value captured, no fulfilment, compensation failed/stuck/partial/absent), the money-moved-without-recorded-capture row, and a terminal-state row that re-checks the compensation arm before closing. Suggested owner queues are recommendations, not verified assignments.

## Step 6 — Guardrails for downstream agents (§6)

Default-deny. Per-agent permitted/prohibited table (mapping, analyst, supervision, doer, human); dangerous GETs (state-changing reads) listed explicitly; restricted operations (webhook replay, compensation initiation/update, fulfilment execution, callback replay, state-refresh writes); cURL examples are documentation only and never executable; close with the enforcement-needed list.

## Step 7 — Assemble artifacts

Fill [templates/journey_map_template.md](templates/journey_map_template.md) and [templates/draft_template.json](templates/draft_template.json). The draft must have `activate: false`, `approval: null`, all `production_bindings` null until verified, and the promise/safety/guardrails objects. Summarize to the user with artifact links, unresolved gaps, and activation blockers.

## Step 8 — Validate and fix until green

```
python3 .cursor/skills/product-journey-mapper/scripts/validate_outputs.py <output_dir>
```

Run from the workspace root (or pass the script's absolute path). Fix all reported failures and re-run until it passes. The validator checks JSON validity, per-case row and hash parity, interval arithmetic, percentile consistency, promise-count agreement, draft inactivity, CSV headers, required document sections, document timing figures against the results files, leftover placeholders, and that **every `*_results.json` in the output directory is referenced from the document** (no orphan evidence files). The exemplar at the workspace root passes it unchanged — if a new journey's output cannot pass, the output (or an assumption baked into it) is wrong, not the validator. Connected agents can run the same check as the `validate_journey_outputs` tool on the `acko-owe-data` MCP server.

## Hard rules

- Read-only discovery. No application API calls, no writes, no webhook replay. **GET ≠ read-only** — verify side effects before treating any endpoint as a probe.
- No credentials or raw PII in artifacts; minimum necessary fields; hashes are pseudonyms and stay access-controlled.
- No invented numbers: missing stays missing, `n=0` stays `n=0`, unverified stays unverified, snapshots are latest-row not point-in-time, timelines are latest-entry not event history. Zero-overlap key spaces read as "unjoinable", never "no activity". Batch-written timestamps make within-batch ordering unobservable — say so; small-n branches stay descriptive-only and count-labelled.
- No node omission for convenience: a known middle step with thin evidence is drawn as a candidate node with its evidence class, not dropped from the graph.
- Observed percentiles are **not** SLAs; the overall deadline, per-step deadlines and a **separate compensation-arm deadline** require Journey Manager approval; retries never reset the original deadline.
- Compensation arm ≠ fulfilment failure, and compensation evidence ≠ settlement proof.
- The draft stays inactive until every production binding, probe side-effect check and control in §7 is verified.

## Resources

- [reference/output-contract.md](reference/output-contract.md) — exact file formats, sections and JSON keys
- [reference/evidence-rules.md](reference/evidence-rules.md) — evidence discipline details
- [reference/middle-layer-discovery.md](reference/middle-layer-discovery.md) — why first-draft graphs miss the fulfilment middle (underwriting/KYC/medical), the mandatory second pass, the bug log and the pre-completion checklist
- [reference/sql-patterns.md](reference/sql-patterns.md) — parameterized SQL skeletons
- [templates/journey_map_template.md](templates/journey_map_template.md) — mapping document skeleton
- [templates/draft_template.json](templates/draft_template.json) — draft JSON skeleton
- [scripts/validate_outputs.py](scripts/validate_outputs.py) — artifact consistency validator
- Exemplar (this workspace root): `Motor_Payment_Policy_Journey.md`, `motor_payment_policy_draft.json`, `step_sla_results.json`, `promise_outcomes_results.json`, `all_case_timings.json`
