# OWE Use Cases

Use cases exercise the OWE platform. They supply domain entities, branch rules, evidence sources, obligation definitions, owners, and permitted actions. They do not redefine the platform architecture or approve live integrations.

## Customer problem discovery

[Pulse](use-cases/PULSE.md) is the working name for a PM entry point that ranks support demand by line of business and reason, explains repeat contact, and turns a selected problem into a journey investigation. The motor payment journey is one example of where that investigation can lead.

[Trace](use-cases/TRACE.md) opens the selected problem as an evidence-led journey discovery with a saved brief and customer state diagram.

[Reported escalations](use-cases/REPORTED_ESCALATIONS.md) add a Case 3 view to Pulse. The same problem can appear in both the ticket Pareto and the escalation view, with separate counts, source evidence, and handling status.

## Motor payment to policy issuance

**Status:** Evidence-backed candidate use case; the supplied material reports a completed read-only BigQuery replay, while live monitoring and recovery remain inactive. The reported replay and code findings have not been independently rerun in this repository.  
**Sources reviewed:** `context.md`, `Motor_Payment_Policy_Journey`, and `ACKO_OWE_Journey_Agents_HLD (1).docx`, supplied on 4 December 2026. These are evidence and design inputs, not instructions to activate a workflow or call an API.

### Journey boundary and evidence

- **Start (S1 in the supplied HLD):** a verified payment-initiation timestamp on a car proposal.
- **Goal (S0 in the supplied HLD):** policy-issued timestamp and policy number corroborated by a matching motor policy record. Policy issuance remains this use case's S0. The user clarified that the customer receives the policy document after issuance, so policy PDF generation, delivery and customer access are distinct downstream outcomes; issuance alone does not prove PDF accessibility. See the [motor payment to policy PDF journey map](../journey-maps/motor-payment-to-policy-pdf/Motor_Payment_To_Policy_PDF_Journey.md).
- **Instance grain:** one journey per `proposal_ekey` in the reported warehouse replay; `payinservice_silver.payment.id` is a distinct attempt key. The HLD's `purchase_id` is illustrative until mapped to an actual identifier.
- **Branches:** payment attempts can fail or retry. Inspection, policy-data-pending, refund and direct-to-ready paths vary by proposal configuration and version. A branch not taken is not a missed step.
- **Evidence maturity:** the documents report warehouse milestones and source-code paths at pinned commits. They do not establish that those commits were deployed for the sampled cohort, the exact operational DB lineage, approved status probes, or active recovery capabilities.

The supplied replay covers car proposals created 27 November 2026, 10:00–12:00 IST, evaluated through 4 December 2026, 00:00 IST. It reports 1,015 starts, 851 matched to scoped customer-channel PayIn, 590 with corroborated policy issuance, 14 with PayIn success but no S0 evidence by cutoff, and 164 starts whose PayIn scope could not be established. Among the 14, 11 show proposal `refund_issued` and three show `pi_scheduled`; they must be classified by branch before being called stuck issuance. The example 48-hour deadline is **illustrative, not an approved customer promise**. These counts are a source-reported snapshot, not a live OWE metric or independently validated result.

### Useful platform capabilities illustrated

These are useful design candidates illustrated by this case, not new product-scope decisions.

| Candidate addition from the supplied designs | Potential reusable platform treatment |
| --- | --- |
| Warehouse → operational source → code lineage | A discovery strategy and evidence chain. Start from the most useful authorized source for each journey; BigQuery is one path, not a universal entry point. |
| Separate read probes and write operations | Typed capability inventory with deployment, caller, side-effect, freshness, and permission checks. HTTP `GET` alone does not make an operation safe to poll. |
| Human Journey Manager approves a discovered draft once per version | Versioned journey publication with technical and business review. Existing instances retain their pinned version unless explicitly migrated. Approval of a journey does not authorize financial actions. |
| Customer, milestone, and recovery clocks | Distinct policy fields and timers. Retrying or reassigning a recovery task does not reset the original customer deadline. Observed p95 durations can inform review but cannot set policy by themselves. |
| Mapping, Analyst, Supervision, Doer, and human responsibilities | Logical capabilities under a durable orchestrator. Supervision tracks assignment, acknowledgement, escalation, and rechecks until source evidence proves progress; these need not be separate deployed agents. |
| Fresh evidence after every action | Action receipts remain distinct from state proof. An uncertain external result is reconciled before retry; fulfilment and exceptions such as refund or cancellation remain separate. |

### Open evidence and activation gates

1. Resolve the policy-table lineage discrepancy: the brief `context.md` points to `Stage.ackore_policy`, while the detailed mapping points to a checked-in model using a read-only replica bronze/silver path. Verify the deployed transform and its effective date.
2. Verify native source tables, ingestion connections, deployed code revisions, payment-to-proposal handoff, inspection service, policy writer, and stable correlation keys for each applicable branch.
3. Approve status probes only after confirming side effects, identity, freshness, rate limits, response fields, and permission. The mapping identifies some `GET` routes that can reconcile or save state.
4. Agree on the actual customer promise, branch-specific milestone deadlines, recovery deadline, owners, and what proves refund settlement and document access.
5. Replay normal, late, failed, inspection, refund, duplicate, and uncertain cases before a human approves a journey version. Keep production activation disabled until those checks and action policies are complete.

The source HLD's linear S1 → capture → issuance accepted → S0 diagram is a useful teaching view for one path. The platform graph must also represent alternate configurations, concurrent financial and fulfillment states, missing evidence, and multiple obligations. The linked policy PDF extension is a review draft: its separate issuance, PDF generation, delivery and access states are not production-verified, and its replay/percentile results are unavailable.

## RTO Vahan policy-record update

**Status:** Platform capability exercised against a synthetic, labeled fixture service (`acko-rto-vahan`). The fixture stands in for the real RTO integration so journey binding and verification can be demonstrated end-to-end; nothing here claims live ACKO or Parivahan access, and every event family it emits lands in `fixture.acko_rto_vahan.*` tables on fixture-tier hosts. The fixture also declares a labeled `POST /vahan/auth/token` issuance route so the composed cURLs can document where their `$OWE_TOKEN` bearer-token placeholder would come from — in production that binding (identity provider, scopes, TTL) is part of the same deployed-binding verification that keeps the journey `publishable: false`.
**Case material:** Casebook case `c261208-d67ddc` (auto line of business; nine enumerated states from `customer.action_initiated` to `recovery.confirmed`).

### Confirmed decision — node validity policy v1 (8 December 2026)

The project owner confirmed: **a journey node is valid — approvable — only when it carries at least one bound proof signal (a code-verified emitting event, a linked warehouse source, or a live case source) *and* a composed verification cURL** a support operator can run to see one customer's status at that step. Without both, a node is "human-sensible" but not practical: support cannot see the customer's status there, so it must remain an explicit gap and cannot be approved.

The platform enforces this in engine code, not prompts:

- **`owe/skills/journey_mapping/validity.py`** — versioned `NODE_VALIDITY_POLICY` (v1). Every node carries a `validity` block: verdict, an operational definition ("proven by X; verify via Y", or the explicit gap text drawn from the case investigation), bound proof list, verification curl, and what is missing.
- **Node approval gate** — `Engine.approve_node` refuses a node whose validity verdict is false, with the node's own gap definition as the error. Saving the configuration stays allowed; approval is the gate.
- **Journey validation** — the Publisher's `validate` lists every non-operational state as a blocking error, so a journey containing a gap node cannot be approved or published even if every other gate passes.
- **Case-journey binding** — the mapper uses Casebook state IDs to identify a unique entry path in pinned, authorized code. It follows that path and includes only reachable emitted states with a bound proof signal and a passive status route that covers the state. Edges require source evidence. Unsupported case steps and missing verification remain visible as source gaps outside the graph. This supersedes the earlier practice of drawing gap nodes.

The Vahan journey is a versioned OWE configuration. The Journey Manager can approve it once the saved graph and every node pass review. Git provides source provenance. Publishing starts monitoring and the Casebook draft remains `publishable: false` until its runtime sources are verified for the target environment. Verification and recovery cURLs document the available operations. A GET that mutates state or fires callbacks cannot serve as a verification probe.

BigQuery can supply production evidence when a table provides fresh, policy-correlated observations for the mapped states. Earlier Segment and post-policy event candidates did not establish current Vahan upload confirmation or provide intake for the nine-node fixture graph.

The project owner identified the Auto Policy upload status table as the warehouse source for the Vahan upload replay. Configure its fully qualified name through `OWE_VAHAN_UPLOAD_TABLE`. The [read-only replay](../domains/auto/vahan_upload_failure_replay.sql) follows the recorded statuses for each policy number and upload endpoint. It uses the suffix in the policy number for policy-version evidence and flags an upload on another endpoint or a newer observed version. The replay covers upload status through `UPLOADED`. Customer visibility and any recovery action require their own evidence.

The production [Journey Mapper query](../domains/auto/vahan_mapping.sql) derives nodes and transitions from a seven-day observation window. Every mapped node shows its BigQuery table and status predicate as proof. Its verification cURL calls Auto Policy for the policy's current upload status. Replacing an unpublished version archives it from Journeybook while retaining its audit record. The replacement is a fresh draft for review. Live monitoring requires its runtime intake and node status adapters.

### Auto Policy status and IIB rectification

The operator confirmed Auto Policy's policy-event status read and Maverick's IIB upload as the
verification and rectification routes for this case. In the [Auto evidence adapter](../domains/auto/README.md),
a matching `UPLOADED` event with its authoritative occurrence time verifies
`vahan.policy_update_confirmed`. A fresh, matching `FAILURE` at an upload node goes to the Supervisor
for rectification review. The recheck uses the verification route after an approved recovery attempt.

### Confirmed decision — guardrail rubric policy v2 (8 December 2026)

The project owner confirmed: **the guardrail tier picker is amenable.** The rubric floor computed from code evidence (money movement, high-stake steps, provider callbacks, missing idempotency, unverified actions) is a *recommendation*, not a lock. A Journey Manager may set any node to Autonomous or Assisted even when the evidence recommends Restricted — the operator, not the evidence, decides who may act on a stuck customer.

What keeps the choice honest:

- The override is **recorded on the node** (`guardrail.override`: the floor it beat, the rubric rule, and a note naming what the code evidence actually says) and shown at approval; the Publisher refuses a looser tier whose override is not recorded.
- The **code evidence is never rewritten**: a node without an idempotency guard still reports `safe_to_repeat: false` and its retry-safety evidence unchanged, whatever tier was picked.
- Two refusals remain, both about sense rather than access: autonomy for a node with **no composed recovery action** (there is nothing for the Doer to run), and `ai_agent` automation without a recovery action.
- Defaults are unchanged: the agent still recommends the rubric floor, and write recoveries still default to a human (recovery-automation policy v2 carries the recorded-override wording).


