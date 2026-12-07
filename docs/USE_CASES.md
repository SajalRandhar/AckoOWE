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
