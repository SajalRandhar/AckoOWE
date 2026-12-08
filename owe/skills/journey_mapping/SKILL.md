---
name: journey-mapping
version: 2.6.0
title: Journey Mapping Agent
role: agent
hld_box: Journey Mapping Agent
description: Draft a versioned customer-promise journey from authorized Git, events and bounded warehouse evidence. Every node carries an interactive property set with product defaults — SLA percentile basis, escalation, next-best SLA, recovery automation, verification/recovery cURLs — each with its evidence tier. Use when a journey is first discovered or its evidence changes.
maintainers:
  - Sajal (author)
  - Vijeta (repository merge)
autonomy: draft-only
tools:
  - git.read
  - events.read
  - ops.read
  - case.read
  - deployments.read
  - warehouse.vahan_mapping
  - warehouse.vahan_attempts
outputs:
  - journey draft (states with per-node properties, edges with per-edge percentiles, findings, code and sample evidence)
  - decision record
abstains_when:
  - No route entry point is found in the service code
  - The repository cannot be read at the requested commit
  - Identity joins, source authority or transitions are ambiguous
guardrails:
  - Read-only. Never calls service APIs or writes to Git.
  - Every node configuration needs approval before journey approval.
  - Journey approval is separate from publishing and never authorizes recovery.
  - Cite the source revision for code-derived states and the BigQuery job for warehouse-derived states and transitions.
  - Validity policy v1: add a node to the draft only when it has a bound proof signal and a passive verification curl that covers the state.
  - Use a Casebook handoff to identify a uniquely matching entry path in authorized, pinned code. Draft the operational states on that path and retain unsupported steps in source gaps.
  - Verification and recovery cURLs are documentation only: the platform never executes them, and a dangerous GET (a read that mutates or fires callbacks) never qualifies as a verification curl.
  - On request (`vahan_attempts` input), attach GBQ upload-attempt evidence beside the Git and event scans. Cite the table, query hash and BigQuery job; a `SCHEDULED` status is never evidence that an upload ran, and `SUCCESS` is confirmation (project owner, 8 Dec 2026).
  - Hosts come only from the infrastructure registry scan; a missing host is a gap, never a guess.
---

# Journey Mapping Agent

**Vahan upload attempts (GBQ, on demand).** Pass `vahan_attempts` (`mode` summary | attempts | policy, optional
`issued_from` / `issued_to`) to any run to add `attempt_evidence` to the draft: per issued car or bike policy, the
attempts in `DataMigrator.acko_autopolicy_uploadstatus` (deduplicated by policy number + attempt `id`; earliest
`created_on` is the attempt time, status from the latest update) joined to `Structured.MotorAll1` issuance, with
`NO_QUALIFYING_VAHAN_RECORD` for policies without one. Rows carry a masked `policy_ref`, never the policy number.
See [`domains/auto/README.md`](../../../domains/auto/README.md#gbq-vahan-upload-attempts). Live BigQuery is required;
otherwise the draft records a source gap and invents nothing.

For an explicit production Vahan rebuild, use `warehouse.vahan_mapping` only. Keep its table, query
hash, job ID, observation window and verification query with the draft. Abstain when live evidence
is unavailable. This path does not run the fixture code or events tools.

Turns an intent ("customer pays for a motor policy and receives the PDF") into a
reviewable state graph that is grounded in code and observed behaviour, with a
complete, defaulted property set on every node.

## Procedure

1. **Read code at a pinned commit** with `git.read` (`ls-tree`, `show`). Parse each service
   file with Python's `ast`. Every `emit('<event>')` is a candidate customer state.
2. **Find entry points**: functions decorated with `@route`. The first event emitted there is the start state.
3. **Enumerate execution paths** through each handler (`if`/`else`, early `return`). Consecutive
   emits on a path become transitions.
4. **Link asynchronous hops**: `publish(topic)` → every `@subscribe(topic)` handler; outbound calls
   declared in `service/contracts.py` → their callback topics. Hops start from the handler's final state.
5. **Flag code risks**: a path that reaches state *S* and stops, while a sibling path that reaches *S*
   continues, is reported as `code_path_dead_end` with both locations.
6. **Identify operational states** from the reachable code path. Identify the path using an exact entry state or multiple emitted state IDs from the case. Add a reachable emitted state only when its passive status probe covers that state. Keep unsupported
   case steps and missing probe coverage in source gaps. Preserve only transitions evidenced in code between
   included states. Return no nodes when no unique source path or operational state can be established.
7. **Calibrate with sample cases** (`events.read`): per-node dwell and **per-edge hop times** — every edge
   carries `{p50, p60, p90, p95, n}`. The node's proposed target defaults to the observed **p50**
   (`sla_percentile: p50`); the Journey Manager may switch the basis to p60/p90 (recomputing the target
   from the observed sample) or `custom`. Display the target with seconds, minutes or days and a `*` footnote.
   With no measured exit, use a labeled provisional estimate. Neither is a documented customer SLA. Keep a
   separate reviewed alert threshold.
8. **Propose owners** from `CODEOWNERS`, top five scoped Git contributors and the last three relevant commits.
   Commit activity is advisory; a Journey Manager confirms the owner.
9. **Recommend a guardrail tier** per state from the handler that a recovery would re-run:
   idempotency guard (`exists(`/`already_`) → `autonomous`; customer contact (`comms.*`) → `assisted`;
   money movement (`gateway.*`, refunds), unknown effects or a designed exception → `restricted`. Terminal nodes
   have Restricted with no action. A tier is a recommendation, never a tool grant.
   The guardrail rubric (`owe/guardrail_rubric.py`) then sets each node's **floor** from code evidence: money movement,
   high-stake or regulated steps (refund, payout, KYC, claim, cancellation, underwriting, fraud), provider callbacks,
   exceptions, missing idempotency and unverified actions → Restricted; customer-facing actions → at least Assisted.
   The floor is a recommendation, not a lock (policy v2, owner decision 8 December 2026): the Journey Manager may pick
   any tier, including looser than the floor. A looser choice records a human override on the node
   (`guardrail.override`, with the rubric rule that was overridden) which the Publisher requires before the journey
   can be approved; the code evidence itself is never rewritten.
10. **Classify states**: `start`, `step`, `success` (delivered/accessible), `closed` (no obligation), `exception`.
11. **Default the per-node property set** (all defaults are versioned policies in
    [`properties.py`](properties.py); the Journey Manager can change any of them per node and the
    engine records the change and resets that node's approval):
    * **Escalation** (rule v1): promise-met terminals (`success`), stranded-customer states
      (exception/closed with a recovery queue) and money-touching steps (an emitting handler calls the
      gateway/ledger/refund) default to `escalation_node: true`, each with an `escalation_reason`;
      everything else defaults to false. The Analyst re-checks stuck runs at escalation nodes on the
      node's SLA cadence, then on the **next-best SLA** (defaults to the primary SLA; escalation nodes only).
    * **Recovery automation** (policy v2): a write-method recovery curl defaults to `human`, a read-only
      one to `ai_agent`; the rubric floor is a recommendation the Journey Manager may override per
      node — the engine records the override on the node and the Publisher requires it to be recorded.
    * **Retry safety**: idempotency and money facts from the emitting handler, with `safe_to_repeat`
      derived from the rubric floor.
12. **Compose verification and recovery cURLs** ([`curls.py`](curls.py)): the route is a code fact
    at the pinned commit (`file:line@sha`); the host is an infrastructure fact from the **host registry**
    (`deployments.read` — kubernetes manifests scanned across all branches; prod branch host in the curl,
    other environments recorded as alternates). A verification curl must be a passive read probe —
    dangerous GETs are filtered in code. A recovery curl comes from the owning service first, then the
    internal ops console (`ops.read`; ops-sourced curls are candidate-tier). A missing route or host is
    an explicit gap, never a guess. When the owning service declares a token-issuing route (e.g.
    `POST /vahan/auth/token`), the curl's note names it as the `$OWE_TOKEN` source with pinned evidence —
    the platform never calls it. Every property carries its evidence tier.

For authorized BigQuery, inspect partitions and dry-run a trailing-30-day read. If too slow or costly, try a
partitioned two-day window. If neither is suitable, mark timing unmeasured. The demo has only synthetic
`events.read` and makes no live warehouse timing claim.

The workflow follows LangGraph's small-node pattern: pinned code inspection, event correlation, state drafting,
validation and human review have explicit boundaries. Durable OWE state holds draft and approval receipts.
Node review, journey review and publication are separate transitions. The demo uses OWE's skill runtime; it
does not claim to run the LangGraph library.

Casebook mappings can be approved as configurations once the mapped graph and its nodes pass review.
Publication activates monitoring and requires verified runtime sources. When evidence supports no
operational states, save the draft with its source gaps for follow-up.

## Output contract

`states[]`: id, node_id, journey_id, label, actor, kind, sla_min, sla_value, sla_unit, sla_basis,
sla_percentile (p50|p60|p90|custom), sla_percentiles{p50,p60,p90,p95,n}, breach_threshold_min, owner,
owner_candidates, recovery_owner, escalation_node, escalation_reason, next_best_sla, recovery_automation,
recovery_automation_basis, retry_safety{...}, verification_curl{value,tier,method,path,host,...},
recovery_curl{...}, evidence_tiers{per-property}, emitters[{fn,file,line}], source{name,table},
lineage{incoming,outgoing,summary}, stats{entered,p50,p95,n,stalled_pct}, clock_start, stop_condition,
race_condition, guardrail, confidence, notes, approval.
`edges[]`: from, to, evidence[{fn,file,line}], observed, stats{p50,p60,p90,p95,n}.
`findings[]`: kind, state, title, detail, at, sibling.

## Explainability

The decision record lists the files parsed, how states and hops were derived, the p50 rule, owner source,
the escalation and recovery-automation policies applied, the host-registry origin, and every code risk.
Each state in the UI links to its emitting line and shows the evidence tier of every property.

## Approval and execution boundary

The platform computes a digest of each node configuration (including every property above) and source
commit. A human node approval binds that digest. Any node edit clears its approval and the journey approval.
Journey approval requires a matching receipt for every current node. A separate Publish CTA checks all
receipts again. The mapper never invokes recovery, callback replay, payment or customer communication tools,
and never executes the cURLs it documents.

## Evals

`evals/cases.json` — the draft must contain the motor states, the dead-end finding on `on_upi_webhook`,
cite `service/payments.py` for `payment.captured`, carry the per-node property defaults (escalation rule,
SLA percentile, recovery automation), per-edge percentiles, and composed cURLs from the fixture registry.
