# OWE Canonical Semantics & Action Policy (normative for repository)

## Product truths that must never be conflated

1. **as_coded:** static source indicates a possible path at pinned Git revision; execution in production is not proven.
2. **as_observed:** telemetry, traces, CDC or domain events show the path occurred; business correctness is not proven.
3. **inferred:** plausible relation or obligation lacking sufficient direct evidence; keep uncertainty explicit.
4. **business_approved:** authorized business owner has accepted expectation or policy scope with a versioned approval receipt; it is not proof that an individual customer received service.
5. **unknown:** source unavailable, timestamp ambiguous, identity unresolved, or evidence contradictory.

`contracts/interactive-graph.schema.json` stores these as **edge origin/status**, whereas `contracts/evidence.schema.json` uses `code_verified`, `runtime_observed`, `business_approved`, `inferred`, `unknown` for **claim classification**. They serve different purposes; canonical mapping is `as_coded -> code_verified` only if pinned static code exists, `as_observed -> runtime_observed` only with recorded runtime fact. `business_approved` needs authorized approval receipt. Never auto-promote inferred to approved.

## Outcome and time

`payment_gateway_accepted`, `payment_captured`, `ledger_settled`, `order_issued`, `document_accessible`, `refund_completed`, `customer_notified` are distinct signals. A 2xx HTTP/webhook acknowledgement is not financial success. An internally closed case is not a fulfilled obligation. A PR merged is not a customer cure.

Store `occurred_at` (claimed domain occurrence), `recorded_at` (source ingress), `known_at` (what investigator knew), `effective_at` (business effect, if applicable), `due_at`, `fulfilled_at`, and `breached_at` when available. Late evidence can correct current understanding but cannot erase historical breach.

## Authorization vocabulary

Two dimensions MUST be separated:

- **Autonomy mode**: L0 observe (read), L1 recommend (no effect), L2 prepare (draft PR/Jira/email where specifically permitted), L3 execute with independent approval, L4 preauthorized bounded low-risk action. These are workflow modes, **not security classifications**.
- **Action risk**: low, medium, high, critical. Risk is assigned per operation, data, environment, tenant, and blast radius. A low-risk workflow may still require approval. Higher autonomy **never** overrides risk or IAM.

For every external effect: authorize actor and service identity + portfolio + purpose + capability + resource + environment; pin action proposal digest; approval binds digest, reviewer and expiry; apply idempotency key; record attempts/receipts; reconcile uncertain outcomes; verify real domain state independently. Re-authorize at dispatch. A PM may accept journey semantics but does not thereby grant repo merge, production deploy, payment execution or public communications.

## Separation of concerns

`owe-investigation-router` owns intent/task plan; `owe-skill-routing` owns skill selection. `owe-evidence-provenance` owns trust and source refs; `owe-outcome-evidence-verification` owns domain-specific completion checks; `owe-outcome-monitor` owns longitudinal post-fix recovery. `owe-root-cause-analysis` diagnoses; `owe-resolution-planner` proposes; `owe-policy-authorization` authorizes; specialized tools execute; `owe-action-ledger` records effects. `owe-evaluation-lab` runs cross-skill regressions; `owe-agent-evaluation-and-release` owns agent-specific promotion. `owe-skill-creator` authors portable skills; `owe-agent-creator` authors bounded runtime agents.

## Default handling

All connectors remain unconnected templates. Production reads and writes require internal onboarding, data classification, access controls, quotas, owner and security approval, staging evaluation and incident runbooks. Unavailable or stale data produce `partial`/`blocked`, not invented evidence. No raw PII, payment PAN, secrets or unnecessary clinical data in LLM prompts, reports or cross-agent memory.

## Source of truth

The result envelope is specified in `contracts/skill-result.schema.json`. The graph, action-plan, policy and agent schemas hold domain-specific artifacts. Individual skills must reference the canonical contracts, cannot introduce incompatible status enums, and may add separate typed artifacts through a new versioned contract.
