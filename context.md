# ACKO OWE project context

## Goal and current status

ACKO OWE detects missed customer promises and coordinates recovery before the customer has to follow up. The first implemented slice is a read-only BigQuery replay for **customer-initiated motor car payment → policy issued**, with a **disjunctive customer promise**: once a payment is captured, the promise is met by a corroborated policy issuance (S0) **or** by a successfully processed, full-amount refund. The replay, promise-level classification, per-edge observed timings, and a reusable journey-mapping skill are verified at warehouse-evidence level. The live journey is still pending operational lineage, production event/API bindings, a settlement-evidence binding, and Journey Manager approval.

Artifacts are shared with the team at [github.com/SajalRandhar/AckoOWE](https://github.com/SajalRandhar/AckoOWE) — public by owner decision on 2026-12-04. Per-case data is pseudonymous (salted SHA256); the per-run salt is kept local and is **not** committed.

A second journey is mapped in the same format: **retail health payment → policy issued** (`journey-maps/health_payment_policy/`, PR #1 by Vijeta Marwah). It surfaced the underwriting middle — STP/tele-mer eligibility and PPMC home/lab tests — which the proposal version machine never records after payment starts, and two skill hardenings now apply to every future mapping: a mandatory fulfilment-middle discovery pass, and count-labelled (not timed) edges where evidence is too thin for percentiles.

## Design decisions

| Role | Responsibility |
|---|---|
| **Journey Mapping Agent** | Discovers source lineage and code, reconstructs the journey, verifies evidence on sample cases, and proposes the overall SLA, step deadlines, owners, and fallbacks. |
| **Journey Manager** | Human reviewer who verifies every state, transition, evidence binding, SLA, accountable owner and recovery-action contract. Approves an immutable journey version before activation. Maintains the route/event risk tier and action allowlists; approval of a journey does not grant API permissions. |
| **Analyst Agent** | Finds cases with S1 recorded and an overdue step or missing S0 by the promise deadline. Identifies the blocked transition, attaches evidence, and recommends an owner from the approved config. |
| **Supervision Agent** | Assigns each approved recovery action to its named owner or eligible Doer Agent, tracks the recovery SLA, gathers fresh evidence, and escalates until the owner approves completion or the case is resolved. It never advances on an action response alone. |
| **Action owner** | Accepts the assignment, uses an approved human-trigger route for high-risk actions or confirms completion evidence, and explicitly approves the next-step transition. The next step remains blocked until that approval is recorded. |
| **Doer Agent** | May self-trigger only a route/event explicitly allowlisted as low-criticality, side-effect-bounded, idempotent, reversible, and pre-approved for the journey version and case scope. Human-only and unverified operations are unavailable to agents. |
| **Human specialist** | Handles high-criticality, financial, policy, customer-impacting, ambiguous, or unverified actions using their own authorized access. OWE records the approval and evidence; it does not run these actions. |

### Journey Manager review and recovery gate

The draft-to-live handoff is an explicit review, not a single blanket approval. The Journey Manager reviews all states and branch transitions against evidence, approves the overall customer promise and each separate step/recovery deadline, confirms an accountable owner and fallback for every step, and approves each recovery action's API/event evidence, side effects, preconditions, idempotency, criticality, allowed trigger mode, and post-action proof. A missing item leaves the version in `needs_review`; production bindings and permissions stay off.

At case time, the supervision queue shows the blocked state, last fresh evidence, original customer deadline, recovery deadline, action, criticality, accountable owner, trigger mode, and approval status. An owner may approve an action plan or trigger a human-only action through their independently authorized channel. An eligible low-risk action may self-trigger only after its exact capability is pre-approved in the journey version. In both paths, OWE waits for fresh source evidence and the assigned owner's explicit completion approval before moving to the next journey step. Retries do not reset customer or recovery deadlines. This project does not execute any application API or event as part of review or discovery.

The initial route inventory and review prototype are in [`journey-manager/`](journey-manager/README.md). The AI self-trigger allowlist is empty because no recovery trigger is currently verified as low-risk and production-bound.

The state machine runs from **S1**, the first verified event, to the promise-met ends. Keep the overall customer SLA, issuance step deadlines, a **separate refund-completion deadline**, and the recovery task SLA separate. Retries and escalation preserve the original customer deadline. A verified S0 closes the promise via the fulfilment arm. A PayIn refund record with latest status `refunded` covering the full captured amount closes the refund arm **provisionally** — bank-settlement proof is a separate, still-unverified gate, and a proposal status of `refund_issued` alone proves nothing. A captured payment with a confirmed no-issue disposition and a refund that is failed, stuck, partial or absent is a **promise breach**, not closure. Absence of recorded capture is not proof that no money moved: one sampled case has a `refunded` record with no recorded payment success.

## Repeatable discovery flow

1. **Scope the search.** Specify the process, product, environment, candidate business keys, approved warehouse and repo scope, and sample window. Start with BigQuery metadata and collect relevant tables, views, columns, and identifiers.
2. **Trace to the operational source.** Follow warehouse transformations, staging and bronze layers, and ingestion or replication config. Record the verified connection or catalog URL and the native database, schema, and table. Preserve unresolved links.
3. **Trace native tables into GitHub.** Use the verified native table and keys to identify the owning repo and module. Inspect migrations, ORM mappings, queries, API handlers, event consumers, and jobs. Capture commit and file references.
4. **Catalog reads and writes separately.** For writes, record the first insert, initial state, subsequent state changes, guards, relevant fields, and persisted effects. For reads, record the status probe, lookup key, returned fields, and how to interpret absent, pending, stale, or terminal results. Record verified methods, routes, event names, request/response shapes, and cURL examples once available. Discovery uses read-only access. **A GET is not necessarily read-only** — payment `/verify`, `/details` and the proposal V2 GET can mutate or trigger callbacks.
5. **Shortlist and validate.** Collapse aliases and replicas, then select the smallest set that proves the required milestones and joins. Keep supporting sources and record why other candidates were excluded or remain unresolved. Validate transitions and durations against representative success, failure, refunded and unfinished cases.
6. **Publish a reviewable draft.** Include evidence, transition and status-probe mappings, SLA and owner recommendations, and open items. Require verified bindings and Journey Manager approval before activation.

This flow is codified as the **journey-mapper** skill in `.cursor/skills/product-journey-mapper/` (SKILL.md steps, output contract, evidence rules, SQL patterns, templates, and an output validator). Step 1 includes a mandatory second discovery pass for the fulfilment middle (underwriting, KYC, medical evaluation — `reference/middle-layer-discovery.md`). New journeys are mapped into `journey-maps/<journey-slug>/` in the same artifact format as the motor exemplar; the health mapping is the second example.

## Verified motor Payments map

The replay runs in BigQuery project `storm-wall-185017`, location `asia-south1`. It scopes to proposal `product = 'car'`, PayIn `lob = 'auto'`, and apps `android_app_native`, `ios_app_native`, `mweb`, and `web`.

| Stage | Verified warehouse evidence |
|---|---|
| **S1. Payment initiated** | `DataMigrator.proposal_builder_auto_proposal` contains `data.timeline.payment_initiated` in Unix milliseconds. The replay joins to customer-channel PayIn by `proposal_ekey = client_reference_id`. |
| **PayIn success** | `payinservice_silver.payment` records `status = 'success'` and `payment_on`. `pending` and `failure` are distinct attempt states. PayIn `id` is the attempt key. |
| **Policy ready** | The proposal stores `data.timeline.policy_ready`. `DataMigrator.proposal_builder_auto_proposal_history` also contains the literal status `policy_ready`. |
| **S0. Policy issued** | The proposal stores `data.timeline.policy_issued` and `data.policy.policy_number`. The replay corroborates issuance with a matching `Product.ackore_policy_motor.policy_number` recorded at or after S1 and by the cutoff. |
| **Refund evidence** | `payinservice_silver.refund` joins PayIn attempts by `refund.payment_id = payment.id`. In-cutoff records with latest status `refunded` and amount covering the captured payment provisionally close the refund arm; bank settlement remains unverified. |

The replay uses **one journey per `proposal_ekey`**. The observed milestone order is S1 → PayIn success → policy ready → S0; inspection branches (`pi_pending` → `pi_scheduled` → `pi_approved`/rejected/cancelled) and refund branches (`refund_ready` → `refund_issued`) are config/version-dependent alternatives, not one universal path.

| Core object | Verified upstream within BigQuery |
|---|---|
| `DataMigrator.proposal_builder_auto_proposal` | `Stage.proposal_builder_auto_proposal` |
| `payinservice_silver.payment` | `payinservice_bronze.payment` |
| `payinservice_silver.refund` | `payinservice_bronze.refund` |
| `Product.ackore_policy_motor` | `Stage.ackore_policy` |

Checkout telemetry includes `sg_auto_buy_prod.payment_info_received` with `proposal_id` and `order_id`, and `sg_auto_buy_prod.payment_status` with `proposal_id` and observed values `success` and `failure`. The mapping lists these as supporting evidence; telemetry is not authoritative state. Operational backend event topics and producing handlers remain unverified.

## Verified replay output

Sample is motor car proposals created **27 November 2026, 10:00–12:00 IST**, with evidence evaluated through **4 December 2026, 00:00 IST**. The replay uses the available warehouse snapshot and cutoff timestamps. **48 hours** is an illustrative customer deadline only.

| Outcome | Proposals |
|---|---:|
| S1 observed | 1,015 |
| Exact match to scoped customer-channel PayIn | 851 |
| Customer-channel scope unresolved | 164 |
| S0 within 48 hours | 584 |
| S0 after 48 hours | 6 |
| PayIn success, no S0 evidence by cutoff | 14 |
| All recorded attempts failed | 62 |
| Other S1 without PayIn success evidence by cutoff | 185 |

All **590** scoped S0 cases had a matching motor policy record, and **588** had PayIn success, policy ready, and policy issued timestamps in the expected order. Of the 14 with PayIn success and no S0, 11 showed `refund_issued` and three `pi_scheduled`.

**Promise-level outcomes (disjunctive, 851 scoped journeys):**

| Promise outcome | Cases |
|---|---:|
| Met — corroborated policy issued (S0) | 590 |
| Met provisionally — full-amount `refunded` PayIn record, no issuance | 11 |
| Open — inspection pending, refund not yet due | 3 |
| No recorded capture — all recorded attempts failed | 62 |
| No recorded capture — open or abandoned | 184 |
| No recorded capture but a `refunded` record exists | 1 |
| At-risk / breach classes (refund initiated not successful; partial refund; proposal `refund_issued` without PayIn record; paid, no issuance, no refund evidence) | 0 |

**Observed timings (p50 / p95, seconds):** S1 → PayIn success 47/418 (n=604) · PayIn → policy ready 0/1,549 (n=588, all paths) · ready → S0 39/516 (n=590) · **S1 → S0 end-to-end 188/3,866 (n=590)** · refund_ready → refund_issued 0/2 (n=11) · refund record created → `refunded` 100,543/287,272 (n=11) · **S1 → refund-arm completion p50 ≈ 3.2 days (p95 338,694, n=11 — warehouse proxy, settlement unverified)**. Every workflow edge carries its p50 (p95, n) in the journey graph; branches with no timestamp evidence are marked `n=0` (no evidence, never zero duration). Observed percentiles are descriptive statistics, **not SLAs**.

## Production handoff

- **Physical lineage.** Obtain the ingestion or replication mapping past the verified staging and bronze objects. Capture physical source identifiers and catalog links without credentials. Datastream/Dataflow/Dataplex listings were denied for the discovery account; record blockers verbatim.
- **Code and deployment.** Verify the deployed modules against the pinned commits in the journey map: initial write, state-changing handlers, event names, status-read routes, and idempotency rules. Live bindings remain null.
- **Refund closure.** Bind an authoritative refund-status and settlement evidence source (bank/PSP confirmation), define full-amount validation, and validate refund closure separately from proposal status. Warehouse `refunded` is necessary but not settlement proof.
- **SLA decisions.** Journey Manager sets the overall customer SLA, issuance step deadlines, a separate refund-completion deadline, owner/fallback, and the recovery SLA; retries never reset the original deadline.
- **Known blockers.** The proposal-history scan is blocked by the BigQuery cost guard (needs ≥ 265,076,867,072 bytes vs the 15,000,000,000 cap), so pending/failure state-entry timestamps remain unvalidated.

## Project artifacts

| Artifact | Purpose |
|---|---|
| [Acko OWE one-pager](https://docs.google.com/document/d/1dvKdiavHllucYf0TPhqJxWEsj-kMyM8jG7FlQRNlGjA/edit?tab=t.0#heading=h.kasamixbubz7) | Original product brief |
| `Motor_Payment_Policy_Journey.md` | Journey map: workflow graph with per-edge timings, promise outcomes, stuck-state checks, guardrails, activation gates |
| `motor_payment_policy_draft.json` | Inactive machine-readable draft (`activate: false`, all production bindings null) |
| `journey-maps/health_payment_policy/` | Health payment → policy journey map (PR #1): same artifact format, with the underwriting middle as count-labelled edges |
| `journey_replay_ctes.sql`, `replay_original.sql`, `step_sla_analysis.sql`, `all_case_timings.sql`, `promise_outcomes.sql`, `refund_record_age.sql`, `sample_cases.sql`, `history_status_discovery.sql` | Read-only replay and measurement queries |
| `step_sla_results.json`, `all_case_timings.json`, `promise_case_classification.json`, `promise_outcomes_results.json`, `refund_record_age_results.json`, `sample_cases.json` | Verified outputs; per-case files are pseudonymous (salted SHA256, salt not committed) |
| `candidate_tables.json`, `candidate_classification.csv` | BigQuery discovery shortlist and classification |
| `.cursor/skills/product-journey-mapper/` | Reusable journey-mapper skill: SKILL.md, output contract, evidence rules (incl. middle-layer discovery), SQL patterns, templates, validator |
| `mcp-server/` | Shared `acko-owe-data` MCP server: guarded read-only BigQuery + read-only GitHub access + the validator as agent tools; centralizes credentials once per deployment instead of per-person `gh`/`bq` setup (no secrets in the repo) |
| [AckoOWE repository](https://github.com/SajalRandhar/AckoOWE) | Team collaboration; the motor exemplar is the format reference |
| Historical documents (pre-repo, local): `ACKO_OWE_Journey_Agents_HLD.docx`, `ACKO_OWE_Motor_Payment_Journey_Mapping.docx`, `ACKO_OWE_Motor_Payment_to_Policy.sql`, `ACKO_OWE_Motor_Payment_Journey.json` | Superseded by the repository artifacts |

## Team collaboration

- **Map a new journey:** invoke the **journey-mapper** skill with the journey name (e.g. "map the renewal journey"); outputs land in `journey-maps/<slug>/` in the fixed artifact format. Run the fulfilment-middle sweep before calling any graph complete.
- **Data access:** discovery runs through the shared `acko-owe-data` MCP server (`mcp-server/`): one guarded, read-only connection to BigQuery and GitHub, with the read-only, byte-budget and PII rules enforced in code. **Current team path: local stdio** (owner decision, 2026-12-06; the one-URL Cloud Run deployment documented in `mcp-server/README.md` is deferred, not required).
- **Validate every change:** `python3 .cursor/skills/product-journey-mapper/scripts/validate_outputs.py <dir>` must stay green — the motor exemplar at the repo root passes it unchanged.
- **Read-only discipline:** no application API calls, writes, webhook replay, or events during discovery; escalate missing, stale, conflicting or unauthorized evidence instead of guessing.
