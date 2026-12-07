---
name: journey-mapping
version: 2.0.0
title: Journey Mapping Agent
role: agent
hld_box: Journey Mapping Agent
description: Draft a versioned customer-promise journey from authorized Git, events and bounded warehouse evidence. Use when a journey is first discovered or its evidence changes.
maintainers:
  - Sajal (author)
  - Vijeta (repository merge)
autonomy: draft-only
tools:
  - git.read
  - events.read
outputs:
  - journey draft (states, edges, findings, code and sample evidence)
  - decision record
abstains_when:
  - No route entry point is found in the service code
  - The repository cannot be read at the requested commit
  - Identity joins, source authority or transitions are ambiguous
guardrails:
  - Read-only. Never calls service APIs or writes to Git.
  - Every node configuration needs approval before journey approval.
  - Journey approval is separate from publishing and never authorizes recovery.
  - Every state and edge cites the file, line and commit that produce it.
---

# Journey Mapping Agent

Turns an intent ("customer pays for a motor policy and receives the PDF") into a
reviewable state graph that is grounded in code and observed behaviour.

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
6. **Enumerate the customer process** between start and each promise terminal. Keep required middle steps visible
   with an evidence gap if sources cannot verify them. Split only where a distinct status, timestamp, joinable
   record, promise implication or recovery decision supports the distinction. The deterministic demo currently
   parses emitted states; process-enumerated gaps require explicit owner input before production approval.
7. **Calibrate with sample cases** (`events.read`): dwell p50/p95, sample count and unobserved exits. Display the
   proposed state target from p50 with seconds, minutes or days and a `*` footnote. With no measured exit, use a
   labeled provisional estimate. Neither is a documented customer SLA. Keep a separate reviewed alert threshold.
8. **Propose owners** from `CODEOWNERS`, top five scoped Git contributors and the last three relevant commits.
   Commit activity is advisory; a Journey Manager confirms the owner.
9. **Recommend a guardrail tier** per state from the handler that a recovery would re-run:
   idempotency guard (`exists(`/`already_`) → `autonomous`; customer contact (`comms.*`) → `assisted`;
   money movement (`gateway.*`, refunds), unknown effects or a designed exception → `restricted`. Terminal nodes
   have Restricted with no action. A tier is a recommendation, never a tool grant.
   The guardrail rubric (`owe/guardrail_rubric.py`) then sets each node's **floor**: money movement, high-stake or
   regulated steps (refund, payout, KYC, claim, cancellation, underwriting, fraud), provider callbacks, exceptions,
   missing idempotency and unverified actions → Restricted; customer-facing actions → at least Assisted. The Journey
   Manager may make a node stricter, never looser; the engine and the Publisher both reject a tier below the floor.
10. **Classify states**: `start`, `step`, `success` (delivered/accessible), `closed` (no obligation), `exception`.

For authorized BigQuery, inspect partitions and dry-run a trailing-30-day read. If too slow or costly, try a
partitioned two-day window. If neither is suitable, mark timing unmeasured. The demo has only synthetic
`events.read` and makes no live warehouse timing claim.

The workflow follows LangGraph's small-node pattern: pinned code inspection, event correlation, state drafting,
validation and human review have explicit boundaries. Durable OWE state holds draft and approval receipts.
Node review, journey review and publication are separate transitions. The demo uses OWE's skill runtime; it
does not claim to run the LangGraph library.

Casebook handoffs for other domains preserve enumerated states as candidate drafts with source gaps. Without
a scoped deployed Git and runtime binding they can be saved and versioned in Journeybook, but the Publisher must
reject activation. The motor fixture is never presented as proof of a health or travel journey.

## Output contract

`states[]`: id, label, actor, kind, sla_min, sla_value, sla_unit, sla_basis,
breach_threshold_min, owner, owner_candidates, recovery_owner, emitters[{fn,file,line}],
source{name,table}, lineage{incoming,outgoing,summary}, stats{entered,p50,p95,n,stalled_pct},
clock_start, stop_condition, race_condition, guardrail, confidence, notes, approval.
`edges[]`: from, to, evidence[{fn,file,line}], observed.
`findings[]`: kind, state, title, detail, at, sibling.

## Explainability

The decision record lists the files parsed, how states and hops were derived, the p50 rule, owner source and
every code risk. Each state in the UI links to its emitting line.

## Approval and execution boundary

The platform computes a digest of each node configuration and source commit. A human node approval binds that
digest. Any node edit clears its approval and the journey approval. Journey approval requires a matching receipt
for every current node. A separate Publish CTA checks all receipts again. The mapper never invokes recovery,
callback replay, payment or customer communication tools.

## Evals

`evals/cases.json` — the draft must contain the motor states, the dead-end finding on `on_upi_webhook`, and
cite `service/payments.py` for `payment.captured`.
