# Motor Payment to Policy PDF Journey

**Status: review draft; not production-ready.** Discovery date: 5 December 2026. Scope: ACKO motor purchase, candidate BigQuery project `storm-wall-185017`, location `asia-south1`. This is one workflow within motor purchase and servicing; it does not map endorsements, renewals, cancellation, or document storage internals. See [`motor_payment_to_policy_pdf_draft.json`](motor_payment_to_policy_pdf_draft.json). It is an inactive review artifact, not an executable workflow. The local workspace has no Git commit metadata, and checked-in code paths in this workspace are synthetic; deployment and cohort use are unverified.

## 1. Workflow and branches

```mermaid
flowchart TD
    S1["S1: customer starts motor purchase"] -->|"no timestamp evidence (n=0)"| ATT["Payment attempt initiated"]
    ATT -->|"no timestamp evidence (n=0)"| FAIL["Payment failed; attempt may retry"]
    ATT -->|"no timestamp evidence (n=0)"| PAID["Payment success / capture must be verified"]
    PAID -->|"no timestamp evidence (n=0)"| ISSUE["Policy issuance pending"]
    ISSUE -->|"no timestamp evidence (n=0)"| ISSUED["Policy issued; issuance evidence needed"]
    ISSUE -.->|"Breach candidate: value captured, no issuance by approved deadline; deadline not set"| OPEN["Paid, policy not issued: unresolved"]
    ISSUED -->|"no timestamp evidence (n=0)"| PDF["Policy PDF generated"]
    PDF -->|"no timestamp evidence (n=0)"| SENT["Policy document sent to customer"]
    SENT -->|"no timestamp evidence (n=0)"| ACCESS["Promise met: policy document accessible"]
    PDF -.->|"no timestamp evidence (n=0)"| PDFERR["PDF generation or delivery exception"]
    OPEN -->|"no timestamp evidence (n=0)"| REC["Investigate and recover; owner unconfirmed"]
    REC -->|"candidate only; settlement proof required"| REFUND["Promise met provisionally: refund evidence"]
```

**Customer promise (disjunctive).** The user confirms the customer receives the policy document after issuance. The primary fulfillment outcome for this map is an issued policy with the policy PDF accessible to the customer. A refund is present in the existing use-case material as an alternate branch, but this conversation does not approve it as a substitute promise; a refund record also does not prove settlement. Keep the refund terminal provisional until the business owner confirms the policy and authoritative settlement evidence is available.

**Evidence and limits.** “Payment success” is the user-facing phrase; whether it means authorization, capture, or another ledger state needs owner/source validation. Existing use-case material reports an earlier read-only replay of 1,015 starts, 851 matched PayIn, 590 corroborated issuances, 14 PayIn-success/no-issuance-evidence by cutoff, and 164 scope-unconfirmed. Those are reported historical counts, not independently rerun here and not document-delivery counts. The local `domains/payments/discovery_repo` is explicitly synthetic. A pinned ACKO API document example shows a successful response with `document_link` and `policy_number`; it establishes an example response shape only, not production runtime, delivery, or access. [Pinned API example](https://github.com/ackotech/auto_partner_doc/blob/a050315bea62012aee9d78abb6f234983fa0587b/motor_api.yml#L1445-L1475).

S1 is the start of this customer journey. All journey edges currently have **no timestamp evidence (n=0)**. No production event-level replay was run, and `updated_on` snapshot fields are not treated as state-transition times. When validated timestamps exist, p50 will describe the median and p95 the slow tail; both are more informative than a mean for skewed journey durations. These observed percentiles would be descriptive, not SLAs. Customer and recovery deadlines remain unapproved.

## 2. GBQ discovery, lineage and table shortlist

Metadata discovery in `storm-wall-185017` / `asia-south1` verified five named candidate tables, not a complete name-search inventory or an authoritative source list. The candidate names and classifications are in [`candidate_tables.json`](candidate_tables.json) and [`candidate_classification.csv`](candidate_classification.csv). Metadata only was read; no table rows, identifiers, policy data or payment payloads were queried. One silver policy candidate exposes direct identifiers; it is not selected for replay.

| Role | BigQuery object | Upstream and code evidence | Selection / operational link |
|---|---|---|---|
| unresolved proposal candidate | `storm-wall-185017.Stage.ackore_proposal` | Metadata shows `payment_id`, `created_on`, `updated_on`, `product`, and `data`; no verified proposal journey key mapping. | Resolve checked-in transform and data-field contract before selecting columns. |
| unresolved payment candidate | `storm-wall-185017.Stage.payinservice_payment` | Metadata shows `id`, `status`, `client_reference_id`, `created_on`, `updated_on`, `payment_on`; no verified order/proposal join. | Verify payment success semantics and stable join through owning code/ORM. |
| issuance support candidate | `storm-wall-185017.Stage.ackore_policy` | Metadata description says staging table from prod replica; fields include `issued_on`, `policy_number`, `payment_id`, `refund_id`; `data` has a policy tag. | Candidate corroboration only; verify ingestion lineage and authoritative issuance event. |
| refund support candidate | `storm-wall-185017.Stage.ackore_policy_refund` | Metadata shows refund linkage fields and timestamps; no settlement/amount proof established. | Do not close a customer obligation from refund status alone. |
| lineage candidate, not selected | `storm-wall-185017.acko_readonly_replica_silver.ackore_policy` | Metadata schema includes direct identifiers and a silver replica path; the existing use-case record calls out a lineage discrepancy. | Resolve physical lineage and request a least-privilege view before any row query. |

**Shortlist rule.** The tables are candidates because their metadata aligns with named objects in the existing use case. Names and matching fields do not prove physical lineage, grain, join correctness, status authority, or point-in-time history. No native source catalog/connector verification or warehouse replay occurred. A prior source report identifies a policy transform lineage discrepancy; it remains open. Freshness/retention suitability is unverified. No `PERMISSION_DENIED` response was returned during metadata reads; row-level permissions were not tested.

## 3. Event/API inventory and handoffs

| Step/trigger | Read or write and code evidence | Output → next step |
|---|---|---|
| Checkout start | Synthetic local `domains/payments/discovery_repo/checkout.py` emits `payment.initiated`; no deployed code SHA is available in this workspace. | Attempt record → payment processing. |
| Payment success | Synthetic local fixture emits `payment.captured` after a capture call; not proof of ACKO runtime semantics. `Stage.payinservice_payment` metadata is only a candidate. | Authoritative capture evidence → issuance request; actual handoff and idempotency need verification. |
| Payment failure/retry | Synthetic `payment.failed` branch; production retry behavior and retry identity are unverified. | Retry or no-capture exception; absence of recorded capture is not proof that no money moved. |
| Policy issuance | Synthetic checkout calls `issue_policy`; local `signals.json` includes both capture-without-issuance and issuance examples. ACKO API doc sample includes policy fields but does not prove this route is used for purchase. | Corroborated policy number/issued state → PDF generation. |
| PDF generation/publication | Synthetic `publish_document` calls `/documents/publish` and emits `document.accessible`; API doc sample at pinned commit includes a response `document_link`. This does not establish actual generation or publication behavior. | PDF artifact/link → send and access verification. |
| Customer delivery/access | User confirms policy PDF is given after issuance. Channel, delivery receipt, failed-send handling, document retention, and customer open/access event are not identified in reviewed sources. | Verified customer access → primary fulfillment terminal. |
| Refund candidate | Existing use case reports a refund branch; warehouse metadata has a refund table candidate. No API/write route was invoked. | Independently verified settlement and business approval would be required for any compensation terminal. |

A `GET` endpoint is not assumed to be read-only. No ACKO application endpoint was called. No production routes, event configs, scheduled jobs, or deployed revisions were verified in this mapping.

## 4. Status checks when a journey is stuck

These are review checks, not approved customer policy. Missing evidence remains unknown; suggested queues are recommendations only.

| Last state/evidence | Verify … | Stuck or exceptional interpretation / suggested owner |
|---|---|---|
| Attempt initiated | Payment attempt status and provider/ledger evidence with stable attempt identity. | Pending, failed, or unknown attempt; payments operations to confirm authority. |
| Payment success/capture | Capture ledger evidence and amount; check for money movement despite missing success record. | Captured payment is not policy issuance. Payments operations / policy operations review. |
| Issuance pending | Issuance request, callback, branch/configuration, idempotency, and policy record. | User-raised case: payment complete, policy not issued. Deadline and owner remain unapproved/unverified. |
| Policy issued | Policy number and issued timestamp from an authoritative record. | Issuance signal without independent corroboration remains open. |
| Policy PDF generated | Artifact generation result, document-link availability and retention. | Policy exists but PDF absent; document service owner unconfirmed. |
| PDF sent | Channel dispatch and delivery receipt with appropriate privacy controls. | Send failure or unknown receipt is not customer access. Support/communications owner unconfirmed. |
| Document accessible | Approved customer-facing access evidence, not merely internal link creation. | Customer outcome remains open until access proof is authoritative. |
| Refund candidate | Full amount coverage, refund record status, and independent settlement evidence. | Refund initiated/recorded is not settled; payment operations review. |
| Any terminal-like state | Recheck fulfillment/access or independently settled compensation before closure. | Reconcile late/out-of-order events before retry or closure. |

## 5. Individual journey and SLA analysis

Artifacts: `journey_replay_ctes.sql`, `replay_original.sql`, `step_sla_analysis.sql`, `step_sla_results.json`, `all_case_timings.sql`, `all_case_timings.json`, `promise_outcomes.sql`, `promise_case_classification.json`, and `promise_outcomes_results.json`.

The earlier supplied report describes a 27 November 2026, 10:00–12:00 IST cohort with cutoff 4 December 2026, 00:00 IST for issuance; it is not the cohort for this document-access extension and was not rerun. No BigQuery job link exists for this map because no replay was submitted. The four rows in per-case files are synthetic examples from the local fixture only; they are not a production sample. The production journey count for this document-access replay is unavailable, not zero.

| Interval | Start present | Valid ordered | End absent | Negative | p50 | p80 | p90 | p95 | p99 |
|---|---:|---:|---:|---:|---|---|---|---|---|
| Payment success → policy issued | 0 observed | 0 | 0 | 0 | unavailable | unavailable | unavailable | unavailable | unavailable |
| Policy issued → PDF generated | 0 observed | 0 | 0 | 0 | unavailable | unavailable | unavailable | unavailable | unavailable |
| PDF generated → sent | 0 observed | 0 | 0 | 0 | unavailable | unavailable | unavailable | unavailable | unavailable |
| Sent → document accessible | 0 observed | 0 | 0 | 0 | unavailable | unavailable | unavailable | unavailable | unavailable |
| Payment success → document accessible | 0 observed | 0 | 0 | 0 | unavailable | unavailable | unavailable | unavailable | unavailable |

The zeroes above describe **no replayed observations** in the output files, not a zero-duration or zero-customer production result. No interval percentile can be calculated. SLA status is not approved; do not use the earlier illustrative 48-hour example as a commitment.

| Promise outcome class | Production count | Evidence status |
|---|---:|---|
| Policy document accessible | unavailable | No replay; desired primary fulfillment. |
| Paid, policy not issued | unavailable | Reported in existing use case; not rerun. |
| Policy issued, document generation/send/access unresolved | unavailable | No event-level sources identified. |
| Compensation/refund evidence | unavailable | Candidate branch only; settlement unverified and not approved as promise. |
| Synthetic local examples | 4 | Kept separately in JSON; do not aggregate as customer metrics. |

No representative customer cases are included. Hashes in the JSON apply only to synthetic fixture identifiers. There are no observed edge percentiles, end-to-end percentiles, or review thresholds to recommend from this source review.

## 6. Guardrails for downstream agents

Default deny: this draft grants no operational permissions. Any future source reader must be separately authorized and least-privilege; any write or customer communication requires its own approved capability and policy.

| Agent | Permitted after authorization | Prohibited by default / escalation |
|---|---|---|
| Mapping | Read approved source code and metadata; draft candidate graph with provenance. | No app API calls, writes, customer rows, or production claims. |
| Analyst | Run approved, partition-bounded, PII-minimized read-only replay after lineage review. | No raw identifiers, broad scans, or unverifiable join assumptions. |
| Supervision | Track review tasks and recheck authorized read evidence. | No treating a task/PR/message as customer recovery. |
| Doer | Prepare a proposal for a specifically approved action. | No payment/refund/issuance/document mutation, webhook replay, or customer send absent separate runtime authorization. |
| Human owner | Approve business promise, deadline, evidence authority, and permitted recovery. | No approval inferred from this draft or source documentation. |

| Sensitive/state-changing operation | Risk | Required control |
|---|---|---|
| Payment verify/reconcile endpoints, including GET | May mutate state or trigger callbacks. | Treat as dangerous until route behavior and caller permissions are verified. |
| Policy issuance, document publication, callback/webhook replay | May create duplicate fulfillment or mutate customer state. | Deny by default; explicit approved adapter, idempotency key, audit and reconciliation. |
| Refund initiation/update | Financial side effect. | Deny by default; independent approval, amount guard, idempotency and settlement proof. |
| Customer PDF delivery | PII-bearing communication and external side effect. | Separate approved channel, recipient validation, delivery receipt, audit and customer-outcome verification. |
| Warehouse/code/catalog discovery | Sensitive data or scan cost. | Metadata-first; least-privilege fields; partition filters and approved cost controls before replay. |

No cURL command is provided because there is no verified safe probe route or approved operational API binding. Runtime enforcement is not implemented by this document; permissions, approvals, idempotency and audit must be enforced in code.

## 7. Activation gates and remaining work

1. Resolve physical BigQuery lineage for proposal, payment, issuance and refund candidates; validate source schemas and effective dates.
2. Identify deployed services, routes, events and versions for payment success, issuance handoff, PDF generation, customer send and access; establish source authority and idempotency.
3. Validate a privacy-reviewed customer journey key and attempt key across sources; retain payment attempts distinctly and handle retries/out-of-order callbacks.
4. Establish authoritative evidence for payment capture, policy issuance, document generation, send receipt and customer accessibility; separately establish refund amount coverage and settlement if that arm is considered.
5. Approve cohort/cutoff and branch-specific time thresholds using validated timestamps. Observed percentiles are descriptive and cannot set a customer promise by themselves.
6. Have the Journey Manager and business owner confirm whether PDF accessibility defines fulfillment, whether refund is a valid alternative, and the recovery policy. Keep `activate: false` and production bindings null until all gates are complete.
