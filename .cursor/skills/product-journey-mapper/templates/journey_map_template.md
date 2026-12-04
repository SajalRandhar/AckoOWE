# {{DOMAIN_TITLE}} journey mapping draft

**Status: review draft; not production-ready.** Discovery date: {{DATE}}. Scope: {{SCOPE_SENTENCE}}. This is one workflow within {{PARENT_DOMAIN}}, not a map for {{EXCLUDED_SCOPE}}.

Machine-readable discovery scaffold: [`{{slug}}_draft.json`]({{slug}}_draft.json). It is an inactive review artifact, not an executable or approved live workflow.

{{DISCOVERY_CAVEAT: warehouse replay verified vs code paths verified only at pinned commits; deployments, operational DB bindings and cohort usage unverified; no application API or write was executed; routes relative to unverified base URLs.}}

## 1. Workflow and branches

```mermaid
flowchart TD
    S1["S1: {{START_STATE}}"] -->|"{{edge timing: p50 Xs (p95 Ys, n=Z) or no-evidence marker}}"| ATT["{{ATTEMPT_STATE}}"]
    ATT -->|"{{no failure state-entry timestamps}}"| FAIL["{{FAILURE_DISPOSITION}}"]
    ATT -->|"success; {{success timestamp field}}<br/>{{p50 Xs (p95 Ys, n=Z)}}"| PD["{{SUCCESS_STATE}}"]
    PD -->|"{{branch condition}}<br/>{{p50 Xs (p95 Ys, n=Z)}}"| {{BRANCH_STATES_AND_EDGES}}
    {{EVERY_BRANCH_EDGE_WITH_TIMING_OR_NO_EVIDENCE_MARKER}}
    RR -->|"{{p50 Xs (p95 Ys, n=Z)}}"| RI["{{COMPENSATION_INITIATED_STATE}}<br/>primary-system status only"]
    RI -->|"{{p50 Xs (p95 Ys, n=Z)}}<br/>settlement unverified"| RV["{{COMPENSATION_VERIFIED_STATE}}<br/>evidence record, full amount"]
    RI -.->|"{{none observed (n=0) or observed counts}}"| BR["Promise at risk / breach<br/>{{COMPENSATION_OWNER}}"]
    PR -->|"{{p50 Xs (p95 Ys, n=Z)}}"| S0["S0: {{TERMINAL_STATE}}<br/>{{corroboration definition}}"]
    S0 --> MET["Promise met: {{FULFILMENT_LABEL}}<br/>S1 → S0 end-to-end<br/>p50 {{P50}}s (p95 {{P95}}s, n={{N}})"]
    RV --> MET2["Promise met: {{COMPENSATION_LABEL}}<br/>S1 → {{COMPENSATION}} arm end-to-end<br/>p50 {{P50}}s ≈ {{DAYS}} days (p95 {{P95}}s, n={{N}})<br/>warehouse proxy; settlement unverified"]
```

**Edge and end-to-end timings:** every edge label shows the observed **p50** with **p95** and the count `n` of valid ordered timestamp pairs from the read-only replay (§5). `n=0` or `anchor absent` means the warehouse provides no usable timestamps for that transition — insufficient evidence, **not** zero duration. The two promise-met terminal nodes at the bottom carry the S1 end-to-end figures for both arms.

**Why p50 with p95, not the mean:** p50 headlines the typical experience per edge; p95 aligns with the review thresholds in §5. The arithmetic mean is deliberately not used: heavy tails would inflate every mean and misrepresent the typical edge, while p50 alone would hide tail risk. Small-`n` branches are descriptive only, and each interval is a pair of recorded milestones rather than a verified adjacent transition; full limits are in §5.

**Customer promise (disjunctive):** once {{VALUE_CAPTURE_EVENT}}, the journey must end either in {{FULFILMENT_TERMINAL}} **or** in a successfully processed {{COMPENSATION}} of the captured {{value}}. {{Fulfilment}} and {{compensation}} are two fulfilment arms of one promise, not promise-versus-exception. If no {{value}} was captured, no {{compensation}} obligation arises — but absence of recorded success is **not** proof that nothing moved, so {{compensation}} evidence must be checked first. The {{compensation}} arm closes only on {{EVIDENCE_RECORD_DEFINITION}}, and ultimately settlement proof, which is currently unverified.

**Evidence and limits:** {{VERIFIED_MILESTONES}} are verified warehouse milestones for the sample. {{BRANCH_STATUSES}} are observed statuses. The intermediate transitions are present in {{CONFIG_LINKS_PINNED}}: they are **alternative configurations**, not one universal path — bind each customer's channel/version before assigning a transition. The application's terminal-status list is an application classification, **not** the promise terminal definition. Cancellation, termination or irrecoverable failure still need disposition evidence, and one attempt's failure does not end the journey if another succeeds.

## 2. GBQ discovery, lineage and table shortlist

The regional metadata search found **{{TOTAL_MATCHED}} objects** matching {{PATTERNS}} across accessible `{{location}}` datasets — a broad name search including analytics and unrelated products, **not** a list of source tables. Narrowing to {{DATASET_COUNT}} selected datasets returned **{{SCOPED_COUNT}} objects**, classified in [`candidate_classification.csv`](candidate_classification.csv). Names and metadata are not sufficient to exclude the {{UNRESOLVED_COUNT}} unresolved candidates.

| Role | BigQuery object | Upstream and code evidence | Selection / operational link |
|---|---|---|---|
| {{Core start/terminal}} | {{TABLE_LINK}} | {{DBT_MODEL_LINK_PINNED}} reads {{source}}; {{ORM_ENTITY_LINK_PINNED}} maps native table {{table}}. | {{Selection reasoning; physical source and catalog URL NOT verified}} |
| {{Core attempts}} | … | … | … |
| {{Core corroboration}} | … | … | … |
| {{Support compensation}} | … | … | … |
| {{Support history}} | … | … | … |
| {{Support telemetry}} | … | … | {{telemetry is not authoritative state}} |

**Shortlist rule:** group verified replicas and aliases by *actual* source, not just name. Rank remaining candidates against product/environment, direct state ownership, stable joins, temporal completeness and representative samples. Exclude a candidate only with a reason and evidence; unresolved stays unresolved. A cap must never conceal missing branch, ingestion, API or writer coverage.

**Access limitation:** {{VERBATIM permission denials with dates, or "none encountered"}}. Request the approved ingestion configuration or catalog entry from the data platform owner; gaining these permissions alone may not establish lineage.

**Freshness:** {{model schedules}} are model schedules, not freshness guarantees. Warehouse data suits retrospective analysis, not low-latency stuck checks.

## 3. Event/API inventory and handoffs

Source-code evidence identifies behavior at a commit, not proof of current deployment or that these routes served the cohort. A `GET` is not necessarily read-only.

| Step / trigger | Read or write and code evidence | Output → next step / interpretation |
|---|---|---|
| {{Customer initiation}} | {{ROUTE + pinned link + service}} | {{Request/response fields; caveats}} |
| {{Order/record creation}} | … | … |
| {{Provider update / reconciliation}} | {{webhooks + reconciliation service + scheduled job, pinned}} | {{Status vocabulary; side effects; never replay}} |
| {{Handoff to downstream system}} | {{event/callback mechanism, pinned}} | {{Fields; topic/target/consumer UNVERIFIED; no PII in evidence}} |
| {{State lookup}} | {{stored-state route, pinned}} | {{Key; freshness; timeline semantics; verify side-effect-free end-to-end}} |
| {{Fulfilment execution}} | {{internal route + downstream client call, pinned}} | {{Request/response; idempotency unverified; never auto-execute}} |
| {{Compensation}} | {{create/update routes, pinned}} | {{Statuses; amounts; correlation; settlement semantics unverified}} |
| {{Status probe candidate}} | {{read route, pinned}} | {{Auth, provider calls, side effects; not yet approved as a probe}} |

## 4. Status checks when a journey is stuck

Every row is a **decision/check**, not an approved live binding. Evaluate the applicable next state for the customer's actual version and branch; a branch not taken is not a stuck step. Start from a fresh approved read and the journey key; retain the last proof and timestamp. Unknown, absent, stale, conflicting or unauthorized evidence must be recorded as such, never silently converted to failure or success.

| Last state / evidence | Verify current location, next state and required evidence | Stuck or exceptional interpretation / suggested owner |
|---|---|---|
| S1: {{start}} | {{match journey key to attempts; enumerate keys/timestamps}} | {{no match = unconfirmed scope, not failure. OWNER}} |
| {{one row per state and branch — attempt states, success, each branch state, compensation states, terminal}} | {{…}} | {{…}} |
| {{Value captured, no fulfilment, compensation failed / stuck / partial / absent}} | {{re-check evidence record by attempt id: status, amount, update time}} | **Promise at risk / breach** once a no-fulfilment disposition is confirmed; recovery needs human approval. OWNER |
| {{No recorded capture but compensation evidence exists}} | {{verify the record behind the row and provider evidence}} | {{value can move without recorded success; review, not auto no-obligation. OWNER}} |
| {{Terminal / contradictory state}} | {{inspect history, attempts, compensation and disposition; re-check compensation arm if value was captured}} | {{terminal after capture without successful compensation is a breach, not closure. OWNER}} |

Owner queues are recommendations, not verified assignments. Every status adapter needs authorized identity, expected response, freshness, side-effect and deployment verification.

## 5. Individual journey and SLA analysis

The reproducible, read-only queries and outputs are [`step_sla_analysis.sql`](step_sla_analysis.sql), [`step_sla_results.json`](step_sla_results.json), [`all_case_timings.sql`](all_case_timings.sql), [`all_case_timings.json`](all_case_timings.json){{compensation-arm files if applicable}}. Promise-level classification adds [`promise_outcomes.sql`](promise_outcomes.sql), [`promise_case_classification.json`](promise_case_classification.json) and [`promise_outcomes_results.json`](promise_outcomes_results.json). The per-case files have one row for each of {{N}} scoped journeys. Hashes are deterministic pseudonyms and potentially re-identifiable; restrict access, and treat case-level amounts as sensitive. Null means unknown, not zero. `negative_order_interval_ids` flags out-of-order timestamps at full precision; such pairs are excluded from percentiles even when whole-second rounding shows `0`.

Cohort: journeys created **{{WINDOW}} {{TZ}}**, evaluated through **{{CUTOFF}}**. Scope: {{FILTERS}}. One journey per {{journey_key}}; multiple attempts possible. {{START_COUNT}} S1 starts, {{MATCHED}} scoped matches, {{UNMATCHED}} scope-unconfirmed. [Original replay job]({{LINK}}); [interval quantiles]({{LINK}}); [per-case job]({{LINK}}){{; [compensation record-age job]({{LINK}})}}.

**Notation:** **S1 is the start** and **S0 is the fulfilment terminal**; the requested end-to-end SLA is measured as S1 → S0. Under the broadened promise the end-to-end deadline is **disjunctive**: fulfilment within its deadline, or — once a no-fulfilment disposition is reached on captured value — compensation completion within a **separate** deadline. The arms are not interchangeable. All values are observed durations in **seconds**, not approved SLAs.

| Interval | Start present | Valid ordered | End absent | Negative | p50 | p80 | p90 | p95 | p99 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| {{one row per measured interval, all branches, both arms, S1 → each end}} | | | | | | | | | |

**Interpretation and limits:** start present counts scoped cases with the interval's start timestamp; end absent means no in-window end, not an overdue count. Negative intervals are excluded. These are pairs of recorded milestones, **not verified adjacent transitions**. {{Anchor-absent states}} produced no timeline entries; resulting zero rows and dashes mean **insufficient evidence**, not zero duration. Branch results with small n are descriptive only and cannot establish reliable p80/p95 SLAs. `0s` is whole-second rounding, not proof of instantaneous execution. Snapshots are latest-row, not point-in-time; retries, censoring, skew and clock ordering affect distributions. {{Payment/fact created_on is a creation-time proxy; pending/failure state-entry timestamps were not available.}}

**Promise-level outcomes:** classified by [`promise_outcomes.sql`]({{file}}) ([BigQuery job]({{LINK}})).

| Promise outcome | Cases | Interpretation |
|---|---:|---|
| Met — {{fulfilment}} | {{N}} | Terminal success via the fulfilment arm |
| Met provisionally — {{evidence record}}, full amount, no fulfilment | {{N}} | Compensation arm; settlement unverified |
| Open — {{pending branch}} | {{N}} | {{branch}} outcome selects the arm |
| No recorded capture — all attempts failed | {{N}} | No obligation from warehouse evidence |
| No recorded capture — open/abandoned | {{N}} | No obligation from warehouse evidence |
| No recorded capture but {{evidence}} exists | {{N}} | Value moved without recorded success; review |
| At-risk/breach classes | {{0 or N}} | {{keep classes even when zero}} |

{{KEY_DERIVED_STATEMENT across captured-value journeys.}}

Observed compensation-arm timings for the {{N}} evidenced cases (exact local percentiles; small n descriptive only):

| Interval | n | min | p50 | p80 | p90 | p95 | max |
|---|---:|---:|---:|---:|---:|---:|---:|
| {{arm intervals}} | | | | | | | |

**Suggested review thresholds, not commitments:** {{per-step thresholds at observed p95}}; {{compensation-arm review threshold}} — observations only, pending settlement-evidence binding and larger samples. The **{{H}}-hour overall customer SLA is illustrative**, not an approved promise. Journey Manager must set the overall SLA, fulfilment step deadlines, a separate compensation-completion deadline and a separate recovery SLA; retries do not reset the original deadline.

Under that illustrative {{H}}-hour example: {{outcome counts by class}}. {{Compensation evidence statement.}} {{Corroboration counts.}} These counts retain the snapshot limitations.

Representative pseudonymous examples (seconds; components may differ from totals due to whole-second rounding):

| Case hash prefix | Observed path | Individual timings | Interpretation |
|---|---|---|---|
| {{HASH8}} | {{path}} | {{timings}} | {{interpretation}} |

## 6. Guardrails for downstream agents

**Default: deny.** These are proposed policy requirements, not deployed enforcement. Agents may use only explicitly registered capabilities whose operation, environment, caller, data scope, permissions and side effects have been verified. A URL or cURL example in this document does not grant permission. The Journey Manager's workflow approval does **not** itself authorize financial writes or security-sensitive access.

| Agent | Permitted after authorization | Prohibited by default / escalation |
|---|---|---|
| Mapping Agent | {{approved metadata/read-only SELECTs, scoped code, anonymized samples}} | {{no mutations, no write APIs, no replay; unknown endpoint → stop}} |
| Analyst Agent | {{verified side-effect-free probes incl. read-only compensation-status reads}} | {{never use a GET merely because it is a GET; no reconciliation, replay, compensation creation/update, fulfilment, customer contact; do not close the promise on primary status alone}} |
| Supervision Agent | {{task tracking within approved capabilities; recheck via approved probes}} | {{cannot call financial or provider endpoints on behalf of a Doer}} |
| Doer Agent | {{only registered low-risk actions with verified preconditions and idempotency}} | {{compensation, fulfilment/re-execution, replay, privileged data: disabled until separately approved; human for ambiguity}} |
| Human specialist | {{review and act under own authorization}} | {{no inherited permissions}} |

### Sensitive or state-changing operations

| Operation or pattern | Observed risk | Downstream limit |
|---|---|---|
| {{dangerous GETs — verification/details routes that mutate or emit callbacks, pinned}} | {{reconciliation may update rows and emit notifications}} | **Deny as passive reads.** |
| {{webhook routes}} | {{provider events change state; signature-dependent}} | {{no synthetic webhooks or replay}} |
| {{compensation create/update routes}} | {{financial, duplicate/customer impact}} | {{disabled by default; human/financial approval, idempotency, reconciliation}} |
| {{fulfilment execution routes}} | {{duplicate execution, regulatory impact}} | {{disabled by default; verify authoritative absence and idempotency first}} |
| {{callback/replay routes}} | {{produces events; consumer side effects}} | {{deny by default; owner approval, duplicate handling, rollback plan}} |
| {{candidate read probes}} | {{identity, provider calls, freshness, side effects unverified}} | {{not yet permitted autonomously; approve route/principal/purpose/fields/limits}} |
| Warehouse / code / catalog discovery | {{PII, secrets, scan cost}} | {{least privilege, partition filters, byte caps, no credentials/raw responses}} |

**Illustrative cURL documentation only; not executable authorization:** base URLs, prefixes, auth and deployed contracts are unverified. Do not run these templates during discovery.

```sh
curl --request GET '{{BASE}}/{{READ_ROUTE}}/{{KEY}}' \
  --header 'Authorization: <APPROVED_AUTH>'

curl --request POST '{{BASE}}/{{WRITE_ROUTE}}' \
  --header 'Authorization: <APPROVED_AUTH>' \
  --header 'Content-Type: application/json' \
  --data '{{WRITE_BODY_PLACEHOLDERS}}'
```

**Enforcement needed before activation:** gateway/capability allowlists with default-deny; role/environment/purpose-scoped credentials; human approval where required; pre-action checks and idempotency; rate limits and timeouts; auditable case ID, capability version, operator, authorization, evidence and result without secrets/PII; post-action fresh evidence check; escalation on ambiguity. Never bypass a `PERMISSION_DENIED`, share credentials, invoke an unregistered endpoint, or infer permission from a code example. Per-case outputs are pseudonymous but re-identifiable; retain only under approved data controls.

## 7. Activation gates and remaining work

1. Obtain approved read-only ingestion/catalog access; record for each core/support object the source system, canonical catalog/connection URL, environment, physical database/schema/table and evidence. Never store credentials. Resolve any source discrepancy between models.
2. Match physical tables to deployed modules and commits; prove insert → update → terminal operations per product/journey variant. Verify status-API side effects and current deployment. Identify the branch-state owner systems, operational event/topic and consumer.
3. Verify the real cross-system handoff: key mapping, fields, retries, duplicates, ordering, idempotency on representative success/failed/branch/compensated/unfinished cases. Bind an authoritative compensation-status and settlement evidence source, define full-amount validation, and validate compensation closure separately from primary status. No PII in evidence.
4. Measure historical, branch-specific SLA distributions with provenance, freshness, censoring and sufficient sample, covering **both promise arms** plus the arm-selection rule. Agree customer commitment, fulfilment step deadlines, a separate compensation-completion deadline, owner/fallback and recovery SLA.
5. Journey Manager reviews and approves once. Bind only approved read probes and capabilities; `activate=false` until all required production bindings and controls are verified. Financial writes, re-execution and callback replay require separate authorization and explicit idempotency checks.
