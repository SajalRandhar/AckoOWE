# ACKO OWE Product Scope

**Status:** Living planning document  
**Updated:** 8 December 2026 (Asia/Kolkata)
**Project stage:** Selected Ackathon 2026 proposal; implementation and production integrations have not been verified.  
**Decision authority:** The project owner decides product scope. Assistant proposals are planning inputs until accepted.

## Purpose and product promise

OWE helps an authorized employee understand how an end-to-end customer journey actually works, find where the experience or a customer obligation breaks, take bounded action, and verify the customer outcome. Its first chosen domain is payments. A useful first question is: “Understand and monitor the motor payment experience through policy issuance and document access.”

The system starts from intent and approved source evidence. It should generate a versioned journey graph with clickable provenance and visible gaps, rather than require a PM to define every state manually. The same underlying graph supports PM, Design, Frontend, Backend, QA, Analytics, Support, Growth, Brand, Operations, and Leadership perspectives, subject to each user's access rights.

The operating loop is **Discover → Understand → Decide → Do → Prove**. “Do” includes approved investigations, engineering and coordination work; “Prove” means checking an authoritative customer outcome, not merely completing an internal task.

## Decision status and precedence

This document separates decisions from proposals and unknowns:

- **[USER DECISION]** Explicit direction in the current conversation or the supplied handover that the user has restated here.
- **[ASSISTANT PROPOSAL]** A concrete design or build choice offered for review. It is not yet an approved inclusion or exclusion.
- **[TO VERIFY]** A fact about ACKO systems, permissions, customer policy, team capacity, or source coverage that has not been established.
- **[HISTORICAL]** An earlier concept retained for reference; it does not override newer decisions.

Newer explicit project-owner decisions supersede older decisions. A scope choice becomes confirmed only when the owner accepts it; changing this file alone does not grant source access or action authority. Record material decisions in the log below, including why they changed.

## Confirmed product direction

| ID | Direction | Status | Design consequence |
| --- | --- | --- | --- |
| D01 | OWE is the selected Ackathon 2026 proposal. | [USER DECISION] | Plan a demonstrable build. |
| D02 | Use enterprise SSO and role or portfolio aware experiences. | [USER DECISION] | Identity, source visibility, approval and action rights must be scoped. |
| D03 | A user can describe a journey in natural language. | [USER DECISION] | Turn intent into a typed, reviewable investigation plan. |
| D04 | Discover journeys from approved code, events, APIs, traces and database state; generate the graph. | [USER DECISION] | The graph is derived from evidence and versioned; PM correction is a review step. |
| D05 | Payments is the first demonstration domain. | [USER DECISION] | Model attempts, orders, money movement, issuance, recovery and communication separately. |
| D06 | OWE acts as a governed doer. | [USER DECISION] | Support bounded diagnosis, Git PRs, Jira, notifications and approved workflows with an audit trail. |
| D07 | Authorized owners may approve narrowly defined recurring issue classes for future action. | [USER DECISION] | Use versioned policies, exact scopes and runtime guards. |
| D08 | Specialized capabilities operate under a central orchestrator. | [USER DECISION] | Durable workflow state and typed inputs/outputs; the number of deployed services is undecided. |
| D09 | The project owner will decide what is in and out of scope. | [USER DECISION, current conversation] | Candidate MVP boundaries below are proposals, not final exclusions. |
| D10 | Keep the repository modular and ready for agentic flows, with clear agent instructions, memory, toolkit, and tests. | [USER DECISION, current conversation] | Follow the [repository architecture](REPOSITORY_ARCHITECTURE.md) as code is added. |
| D11 | Build a configurable OWE platform with Google Workspace SSO and Bifrost as its model gateway. | [USER DECISION, current conversation] | Opening OWE starts Google Workspace SSO whenever an app session is absent. |
| D12 | Pulse serves saved results until someone requests a refresh. | [USER DECISION, current conversation] | Keep a durable snapshot per scope and publish replacements only after successful refresh. |
| D13 | Develop substantial modules with the product owner involved in choices about workflow, data access, and acceptance. | [USER DECISION, current conversation] | Record decisions and review each first working slice together. |
| D14 | Request a personal model key when an employee starts a model-backed task. Default to the Ackathon Bifrost gateway and offer workspace-approved alternatives. | [USER DECISION, current conversation] | An explicit Pulse update runs the versioned clustering job with the employee's selected allowed model. |
| D15 | Support a Connections workspace for inherited BigQuery access and approved GitHub, Jira, email, Slack, and Google Chat integrations. | [USER DECISION, current conversation] | See [Settings and access](SETTINGS_AND_ACCESS.md) for proposed grants and live setup requirements. |
| D16 | Land signed-in employees on a personalized Home. Check inherited BigQuery access at launch when an approved binding is configured. | [USER DECISION, current conversation] | Workspace identity opens Home, Pulse, and Trace. BigQuery access is indicated separately. |
| D17 | Request configured Google data permissions alongside Workspace sign-in. | [USER DECISION, current conversation] | Normal launch lands on Home and the employee's existing OWE session covers navigation. |
| D18 | Use the employee's personal default provider, model, and associated key for explicit Pulse updates. | [USER DECISION, current conversation] | The future live job uses reviewed SQL and approved text inputs with a versioned template to produce a saved Pulse view. |
| D19 | Require Provider and Model controls for every new agent, initially set to the creator's personal default. | [USER DECISION, current conversation] | The shared selector offers models for the selected provider. Each agent version saves its own validated provider and model. |
| D20 | Use a shared enterprise skills library and explain runtime skill selection. | [USER DECISION, current conversation] | Record which skill applies, why it was selected, and which evidence or capabilities are missing. Use explicit handler bindings for execution. |
| D21 | Start signed-in reverse engineering from ACKO GitHub whenever Trace begins. | [USER DECISION, current conversation] | Link GitHub authorization to the employee's Google Workspace session, search within their app-approved read scope, and pin code evidence. |
| D22 | Make Journey Mapping an OWE agent capability. Save node configurations and journey drafts with visible status in Journeybook. | [USER DECISION, 7 Dec 2026] | Use a versioned read-only manifest, durable drafts and a Journeybook view. |
| D23 | Require a separate approval for each node configuration and the whole journey; the journey cannot be approved until every required node is approved. | [USER DECISION, 7 Dec 2026] | Bind approvals to content versions and recheck them before publication. |
| D24 | Auto-recommend Autonomous, Assisted or Restricted per node. Show a proposed p50-based time with units and a footnote, using a bounded two-day warehouse fallback when a longer query is too costly. | [USER DECISION, 7 Dec 2026] | Keep estimates labeled and separate alert thresholds from expected time; no documented customer SLA has been established. |
| D25 | Give journeys unique names, durable versions and a shared database usable by agents for structured and unstructured artifacts. | [USER DECISION, 7 Dec 2026] | Use a common artifact store; local demo uses SQLite and production design targets PostgreSQL with JSONB and text search. |
| D26 | Journey Mapper researches and drafts operational nodes only. | [USER DECISION, 8 Dec 2026] | Admit a state to the graph after binding proof and a passive status check. Keep unresolved steps visible as source gaps. |

## Product and architecture invariants

These rules are part of the current direction and should be visible in designs, contracts, tests, and demos.

1. **Separate kinds of truth.** Show as-described, as-coded, as-observed, as-approved and as-owed facts distinctly. A discovered bug does not become an approved promise. Preserve “as known at the time” for historical review.
2. **Keep business objects distinct.** Customer, order/application, payment intent, payment attempt, authorization, capture, settlement, issuance request, policy, document, refund, contact, issue and obligation have different identities and cardinalities.
3. **Use source authority.** A frontend success screen cannot prove capture; a refund request cannot prove settlement; a policy-issued event alone cannot prove customer document access. Domain owners must validate the actual authority map.
4. **Represent uncertainty.** Missing events, stale feeds, unsampled traces, unknown provider outcomes and ambiguous identity joins appear as gaps or pending states, not confident success or failure.
5. **Keep actions bounded.** Every side effect is tied to a finding, target, permission, policy version, approval when required, idempotency key, receipt and audit record. PR creation, PR merge and deployment are distinct capabilities.
6. **Verify customer outcomes.** Code fixed, PR merged, Jira closed and message sent are intermediate facts. Existing affected customers remain unresolved until the relevant authoritative state or approved recovery proof is observed.
7. **Keep one shared graph.** Role views are authorized projections of the same versioned journey and evidence model, not independent departmental versions of truth.

## Use cases

OWE is the platform product; a journey is one configured application of its discovery, graph, monitoring, action, and verification capabilities. New journeys should reuse those contracts and supply their own entity mapping, evidence authorities, branches, obligation policy, owners, and permitted actions. Adding a use case does not expand or narrow the approved platform scope.

The first documented case is [customer-initiated motor payment to policy issuance](USE_CASES.md#motor-payment-to-policy-issuance). The newly supplied materials report a read-only warehouse replay and candidate code paths for this case. It remains an inactive, unapproved live journey; the use-case record separates reported evidence from unresolved production bindings. Its S1/S0 notation, 48-hour example, and payment-specific branches are case details, not universal OWE semantics.

## Candidate first build

**[ASSISTANT PROPOSAL]** Build one repeatable payments vertical slice end to end. Its exact inclusions and exclusions await a scope decision. The slice should be strong enough to prove discovery, a real generated graph, governed action and customer-level verification.

### User path

1. An employee enters a Motor Payments workspace through SSO or a clearly labeled local role fixture for the demo.
2. They ask OWE to discover checkout through capture, policy issuance and document access, including retries and uncertain outcomes.
3. OWE shows a typed, read-only investigation plan and its source coverage, then analyzes an approved fixture repository plus event and database transition records.
4. A generated graph shows customer states, technical dependencies, observed transitions, gaps, code revision and evidence for each material edge.
5. OWE detects a captured payment whose issuance path is absent or stalled, groups affected attempts by logical order, and presents a testable root-cause hypothesis.
6. A business reviewer confirms the intended customer outcome; an engineer reviews the technical cause and proposed patch. These are separate decisions.
7. OWE prepares a tested sandbox PR, one deduplicated incident and an approved internal notification, with action receipts.
8. A later synthetic sequence verifies issuance and document accessibility for a new eligible case. Earlier affected cases remain open until separately reconciled.

### Engineering workstreams and acceptance checks

| Workstream | Proposed artifact | Minimum acceptance check |
| --- | --- | --- |
| Payments evidence model | Entity and event contracts, source-authority matrix, synthetic fixtures with normal and failure paths. | Two attempts for one order remain distinct; late and duplicate callbacks do not create false capture or duplicate fulfillment. |
| Discovery and graph | Bounded code, telemetry and DB analyzers; provenance store; versioned graph compiler; evidence drawer. | Changing a fixture changes the generated graph; a reviewer can open the supporting code revision and observed record. |
| Diagnosis | Payment anomaly taxonomy, cohort calculation, counterevidence and source-freshness checks. | Captured-without-issuance is found from inputs; stale source or weak correlation produces uncertainty, not a false breach. |
| Governed action | Capability registry, policy gate, approval record, sandbox PR/Jira/notification adapters and durable receipt ledger. | An unauthorized merge or financial action is blocked; repeated requests do not duplicate an incident or side effect. |
| Outcome proof | Obligation definition and instance, authoritative verification result, replayable demo fixture. | A PR or ticket alone cannot close the customer obligation; document accessibility evidence can. |
| Experience | Role-aware home, Ask OWE, generated Journey Canvas, findings, approvals and action timeline. | PM and engineer can inspect the same underlying journey through appropriate permissions. |

### Proposed demonstration scenario

**[ASSISTANT PROPOSAL]** A verified payment capture reaches the payments service, but one callback path fails to publish the downstream issuance request. OWE finds the gap across code and synthetic runtime records, prepares a focused regression-tested patch, routes a PR and incident for review, and separately checks whether the policy and document become available. This is a designed fixture, not a claim about an ACKO defect.

## Product areas to decide, not pre-exclude

The following remain possible product scope. Decide their order and depth against the available team, time, access and desired demo:

| Area | Current state | Decision needed |
| --- | --- | --- |
| Real ACKO source integration | [TO VERIFY] | Which repos, events, traces, DB views, gateway status feeds and source owners can be used? |
| Live SSO and enterprise hosting | [TO VERIFY] | Which identity and deployment paths are approved for the build? |
| Jira, Git and notifications | [TO VERIFY] | Which sandbox or enterprise connectors and side effects are authorized? |
| Production monitoring and customer-level obligations | [TO VERIFY] | Who approves authority, policy wording, deadlines, privacy and response procedures? |
| More payment paths | [ASSISTANT PROPOSAL] | Which of refund, dispute, reversal, reconciliation and document access need full demo coverage? |
| Broader support and ticket workflows | [HISTORICAL, open for future scope] | When should OWE support or replace existing desk functions? |
| Garage and other ACKO journeys | [HISTORICAL examples, open for future scope] | Which domain follows payments, and what reusable connector proof is needed? |
| Automatic merge, deploy or financial operation | [TO VERIFY] | Whether any such capability is ever appropriate; each requires separate authority and controls. |

No permanent out-of-scope list has been approved. An item absent from the proposed first slice is not ruled out of the product.

## Next three build-ready artifacts

1. **Payments evidence pack:** canonical entities, correlation keys, source authority and synthetic normal/adversarial cases, with a small fixture repo and known expected results.
2. **Discovery-to-graph contract:** typed investigation, evidence, edge and graph-version schemas plus runnable connector and compiler boundaries.
3. **Action-and-proof contract:** finding taxonomy, action policy, approval and receipt schemas, a sandbox PR/Jira flow, and customer-outcome verification rules.

These are proposed engineering starting points. Their sequencing can change when the owner sets the first build scope.

## Decisions and inputs needed before live integration

- [TO VERIFY] Repository and service ownership for checkout, payment and issuance.
- [TO VERIFY] Actual payment, settlement, issuance, refund and document-access semantics and authoritative systems.
- [TO VERIFY] Event identity keys, trace coverage, DB/CDC history and source freshness.
- [TO VERIFY] Business-approved customer obligation triggers, timelines and completion proof.
- [TO VERIFY] SSO, model/data boundary, security review, least-privilege source and action scopes.
- [TO VERIFY] Hackathon team, timebox, judging criteria and demo environment.

Work can begin with clearly labeled synthetic fixtures while these inputs are being resolved. Source access is required only when integrating or validating against the corresponding private system.

## Decision log

| Date | Decision or change | Status | Basis |
| --- | --- | --- | --- |
| 8 Dec 2026 | Build journey graphs from operational states. Record unverified steps as source gaps. | [USER DECISION] | Current conversation. |
| 7 Dec 2026 | Node save and approval, journey save and approval, and publication are distinct states; saved journeys appear in Journeybook. | [USER DECISION] | Current conversation. |
| 7 Dec 2026 | Use one common versioned artifact store for agent outputs, including prose and JSON, with unique journey names. | [USER DECISION] | Current conversation. |
| 4 Dec 2026 | Establish this repository as the project root and maintain a living scope document. | [USER DECISION] | Current conversation. |
| 4 Dec 2026 | Keep in/out choices open for explicit later decisions. | [USER DECISION] | Current conversation. |
| 4 Dec 2026 | Use payments-first, discovery-first and governed-doer direction as the planning baseline. | [USER DECISION] | Current request and supplied handover. |
| 4 Dec 2026 | Candidate first build and workstreams above. | [ASSISTANT PROPOSAL] | Derived from the handover; awaiting scope review. |
| 4 Dec 2026 | Keep new journey material in a use-case section without changing platform scope. | [USER DECISION] | Current conversation. |
| 4 Dec 2026 | Require a modular agentic repository structure with instructions, memory, toolkit, and evaluations. | [USER DECISION] | Current conversation. |

| 5 Dec 2026 | Offer workspace-approved model providers alongside Bifrost and design scoped connections and roles in Settings. | [USER DECISION] | Current conversation. |
| 5 Dec 2026 | Start Google Workspace SSO on app launch and show each employee’s BigQuery check result without blocking entry. | [USER DECISION] | Current conversation. |
| 5 Dec 2026 | Combine Google Workspace sign-in and approved Google data consent. | [USER DECISION] | Current conversation. |
| 5 Dec 2026 | Keep the Pulse model default per employee and require the shared Provider and Model controls for every new agent. | [USER DECISION] | Current conversation. |
| 5 Dec 2026 | Integrate the supplied Enterprise Skills library and make runtime routing explainable. | [USER DECISION] | Current conversation and the supplied v1.1.0 release. |
| 5 Dec 2026 | Make automatic source discovery from `ackotech` a core Trace requirement. | [USER DECISION] | Current conversation. |
| 5 Dec 2026 | Build OWE Journey Resolution as one closed loop per the HLD; every agent is a skill package with an enforced tool contract and evals; decisions are recorded in an explainable ledger. | [USER DECISION] | Current conversation and HLD. |
| 5 Dec 2026 | Adopt the PM blueprint: Journey Manager maker-checker locks Autonomous / Assisted / Restricted tiers per state into each published version; Supervision orchestrates until terminal state; payment journey is the pilot. | [USER DECISION] | docs/meetings blueprint. |
| 5 Dec 2026 | No LLM key configuration module; agents are deterministic and evidence-based for explainability. | [USER DECISION] | Current conversation. |
| 5 Dec 2026 | Code-Fix Agent proposes patches learned from Git history on owe/* branches only; merging and deploying need a named engineer approval (release skill). | [ASSISTANT PROPOSAL] | Current build. |
| 5 Dec 2026 | Source knowledge pack (owe/context/sources.json): PayIn silver, policy stage tables, SureOS and SES communication history, Firefly claims; metadata-first, partition-safe, PII-free queries; freshness watermarks prevent false breaches. | [ASSISTANT PROPOSAL] | Aggregate-only BigQuery discovery, 5 Dec 2026. |
| 5 Dec 2026 | SureOS Mongo is the most trusted store for Health, Life and Travel; access is read-only through a connector with cached context. A read-write credential shared in chat must be rotated and replaced by a read-only user. | [USER DECISION] + [TO VERIFY] | Current conversation. |

## Maintenance rule

When product scope changes, update the relevant section and add a dated decision-log row in the same change. Keep rejected or superseded choices traceable without leaving them as active requirements. Each build task should point back to a confirmed direction or an explicitly accepted proposal. If implementation evidence conflicts with this document, surface the conflict and seek a product decision rather than silently rewriting the intended customer outcome.
