# Skill ownership and handoff matrix

Primary ownership avoids triggering multiple agents for the same role. Calling a downstream skill remains subject to separate runtime authorization.

| Skill | Exclusive job | Does NOT own | Next stage |
|---|---|---|---|
| `owe-investigation-router` | A user's investigation objective, portfolio scope, initial investigation record and end-to-end execution plan | Picking individual skill implementations or granting permissions | `owe-skill-routing` |
| `owe-evidence-provenance` | Immutable source citations, freshness, authority labels and claim-to-evidence mappings | Declaring business outcomes fulfilled or determining root causes | `owe-outcome-evidence-verification` |
| `owe-identity-portfolio` | SSO subject mapping, portfolio membership, relationship authorization and persona projections | Entitling a tool invocation solely because a UI role can view it | `owe-policy-authorization` |
| `owe-knowledge-ingestion` | Permissioned source indexing, redaction, document versioning and knowledge freshness | Inferring runtime truth from stale textual documentation | `owe-evidence-provenance` |
| `owe-policy-authorization` | Per-tool ABAC decision, operation/risk classification and immutable authorization receipt | Treating skills, agents or natural-language instructions as a grant of permissions | `owe-human-approval` |
| `owe-human-approval` | Targeted approval requests, reviewer identity, scope and expiring decision receipts | Interpreting a PM click as code-merge or payment authorization | `owe-action-ledger` |
| `owe-action-ledger` | Idempotent action intent, attempt, effect receipt and final outcome linkage | Treating proposed PRs, tasks or emails as verified customer resolution | `owe-outcome-monitor` |
| `owe-skill-routing` | Smallest effective skill set using catalog triggers, prerequisites, exclusions and capabilities | Replanning the business objective or discovering customer identity | `owe-agent-handoff-and-memory` |
| `owe-evaluation-lab` | Cross-skill regression, routing evaluation, prompt injection and action-safety grades | Agent-specific canary decision or generating domain tests | `owe-agent-evaluation-and-release` |
| `owe-journey-discovery` | End-to-end product journey scope, discovery plan and integrated as-coded/as-observed graph | Computing graph mechanics or declaring business obligations approved | `owe-state-machine-inference` |
| `owe-frontend-route-tracer` | Front-end navigation, UI handlers, client state, route guards and API call initiation | Declaring a payment captured from a client success screen | `owe-callgraph-assembler` |
| `owe-ui-event-mapper` | Segment/Amplitude tracking semantics, event taxonomy and UI action correlations | Treating a tracking event as source-of-truth payment status | `owe-event-correlation` |
| `owe-github-code-intelligence` | Repository catalog, ownership, code references, commits and release diffs | Generating code changes or proving a branch executed in production | `owe-api-contract-mapper` |
| `owe-api-contract-mapper` | API endpoint/event contract semantics, callback schemas, status meanings and retry behavior | Implementing runtime call traces or performing production API actions | `owe-callgraph-assembler` |
| `owe-callgraph-assembler` | Typed static/dynamic call edges from UI through handlers, services and asynchronous boundaries | Inferring customer obligations or state transitions without persistence evidence | `owe-state-machine-inference` |
| `owe-state-machine-inference` | Candidate states, guards, transitions, timeouts and versioned state model | Declaring inferred states legally/business approved | `owe-executable-statechart` |
| `owe-event-correlation` | Event joins across client, trace, queue, gateway and DB using approved business keys | Fuzzy-linking customers with shared phones or fabricating missing span context | `owe-process-mining` |
| `owe-process-mining` | Observed execution variants, transition frequencies and bottleneck statistics | Specifying required behavior from historically common behavior | `owe-journey-discovery` |
| `owe-feature-flag-release-lineage` | Cohort exposure attribution and journey differences across deployments | Assuming deployed code was visible to every customer | `owe-journey-drift-detection` |
| `owe-design-friction-detection` | Customer-facing discoverability, comprehension, accessibility signals and UX hypotheses | Changing frontend code or treating rage clicks as certain failure | `owe-ui-design-critic` |
| `owe-data-schema-discovery` | Operational entities, schema/collection metadata and state-field semantics | Treating warehouse table names as authoritative business contracts | `owe-event-correlation` |
| `owe-warehouse-job-patterns` | BigQuery workload fingerprints, principals, schedules, labels and query cost patterns | Concluding which app customers were impacted from metadata queries | `owe-bigquery-lineage` |
| `owe-bigquery-lineage` | Warehouse table read/write dependencies and metadata-to-model lineage | Proving real-time application write order from analytical jobs | `owe-dbt-semantic-lineage` |
| `owe-bigquery-query-analysis` | Safe read-only SQL explanation, dry-run cost checks, and deterministic optimization proposals | Executing DML/DDL or guaranteeing performance without benchmark | `owe-warehouse-job-patterns` |
| `owe-postgres-state-cdc` | Authorized Postgres transaction state, WAL/CDC sequence and relational mutations | Enabling change capture or altering tables without DBA approval | `owe-event-correlation` |
| `owe-mongodb-change-streams` | Authorized document state mutations, resume tokens and change-stream history | Assuming omitted preimage means a field never changed | `owe-event-correlation` |
| `owe-dbt-semantic-lineage` | dbt model dependencies, semantic definitions, transformations and tests | Treating modeled data as the legal system of record | `owe-telemetry-coverage-audit` |
| `owe-telemetry-coverage-audit` | Journey observability gaps and missing/inconsistent instrumentation | Flagging every missing event as failed customer outcome | `owe-journey-discovery` |
| `owe-journey-drift-detection` | Changes between approved expected behavior and new code/observed flow | Assuming a changed graph proves customer harm | `owe-graph-diff-review-workbench` |
| `owe-issue-taxonomy` | Stable issue labels, hierarchy, multi-label attribution and taxonomy change control | Determining root cause solely from symptom classification | `owe-root-cause-analysis` |
| `owe-root-cause-analysis` | Competing root cause hypotheses with evidence and falsification tests | Executing fixes before diagnosis or elevating temporal correlation to causality | `owe-resolution-planner` |
| `owe-payments-state-reconciliation` | Gateway, ledger, order, issuance, refund and settlement consistency investigation | Initiating real charges/refunds or equating callback ack with capture | `owe-payment-duplicate-safety` |
| `owe-payment-duplicate-safety` | Replay/duplicate callback controls, idempotency, outbox and payment-side effect safety | Treating duplicate receipt as grounds to retry a charge automatically | `owe-resolution-planner` |
| `owe-obligation-inference` | Candidate customer promises grounded in exposed terms, product behavior and support commitments | Converting code/telemetry directly into approved entitlements | `owe-human-approval` |
| `owe-outcome-evidence-verification` | Evidence qualifications for a specific obligation, independent of ticket or PR status | Retrospectively deleting a historical breach once fulfillment arrives | `owe-outcome-monitor` |
| `owe-blast-radius` | Affected eligible cohort based on event exposure, entity matching and observed failures | Treating support contacts as the full affected population | `owe-incident-commander` |
| `owe-customer-effort` | Repeat-contact count, transfers, chase time and customer time burden | Substituting a modelled effort score for measured burden | `owe-persona-workspace-experience` |
| `owe-support-contact-graph` | Correct contacts-to-issues-to-obligations linking across tickets and channels | Aggressively merging independent problems into one case | `owe-outcome-evidence-verification` |
| `owe-brand-escalation-signal` | Consent/permissioned public signal triage and incident clustering | Automatically mapping anonymous social mentions to customer identities | `owe-incident-commander` |
| `owe-resolution-planner` | Evidence-ranked candidate remedies and authorized action plan with preconditions | Running external effects or claiming a PR proposal solved incident | `owe-policy-authorization` |
| `owe-github-pr-remediator` | Scoped branch, patch, tests, PR and reviewer handoff for verified code fault | Merging or deploying without independent engineering authorization | `owe-test-generation` |
| `owe-jira-orchestrator` | Jira issue creation, dedupe, routing and linkage to incident/PR | Treating a created ticket as completed customer remediation | `owe-action-ledger` |
| `owe-communications-agent` | Approved internal/customer communication proposals and delivery tracking | Sending claims/medical/payment statements without source verification | `owe-action-ledger` |
| `owe-backend-api-action` | Execute allowlisted low-risk backend commands through policy-checked adapters | Direct database writes or bypass of payment authoritative system | `owe-action-ledger` |
| `owe-replay-simulator` | Deterministic as-known and counterfactual policy/agent replay in isolated sandbox | Claiming what-if simulated interventions changed real customer outcomes | `owe-graph-diff-review-workbench` |
| `owe-incident-commander` | Multi-team incident timeline, owners, status, escalation and customer recovery coordination | Taking over human incident commander judgment or public PR authority | `owe-outcome-monitor` |
| `owe-test-generation` | Regression and adversarial test design from verified defect and code/change scope | Approving a deployment or claiming tests alone demonstrate customer recovery | `owe-evaluation-lab` |
| `owe-pdf-evidence-pack` | Redacted portable evidence dossier with versions, diagrams and approvals | Exporting unrestricted PII/secrets or treating a generated PDF as source evidence | `owe-evidence-provenance` |
| `owe-outcome-monitor` | Post-intervention domain state verification, monitoring windows and residual obligation risk | Equating PR merged, Jira closed or email delivered with customer recovery | `owe-evaluation-lab` |
| `owe-skill-creator` | Agent Skills compliant SKILL.md authoring, non-trigger tests, release and skill evaluation | Creating runnable agents or self-approving changes in IAM/access policy | `owe-evaluation-lab` |
| `owe-ux-intent-to-spec` | Turn persona goals into UX requirements, task flows, acceptance criteria and interaction contracts | Coding interfaces or guessing product policies from screenshots | `owe-design-system-architect` |
| `owe-design-system-architect` | OWE tokens, component contracts, layout patterns and accessible design-system consistency | Generating page-specific fixes without design-contract context | `owe-plan-build-preview-loop` |
| `owe-persona-workspace-experience` | Role-aware workspace navigation, portfolio dashboard and context projection | Using view permissions as backend action grants | `owe-ux-intent-to-spec` |
| `owe-plan-build-preview-loop` | Previewable frontend implementation loop from approved UX specification | Declaring visual preview production ready without accessibility tests | `owe-ui-design-critic` |
| `owe-ui-design-critic` | Heuristic usability review, task friction and visual hierarchy critique | Running accessibility compliance test or opening PR without repro | `owe-accessibility-responsive-auditor` |
| `owe-accessibility-responsive-auditor` | Automated and manual UI accessibility/responsiveness checks across viewports | Claiming WCAG compliance from automated axe pass alone | `owe-browser-user-journey-tester` |
| `owe-browser-user-journey-tester` | Permitted test-environment E2E interaction verification and screenshots | Testing production without permission or auto-merging a PR | `owe-design-to-code-remediator` |
| `owe-design-to-code-remediator` | Minimal scoped UI patch and PR based on reproduced design issue | Changing application logic/payments semantics during cosmetic fix | `owe-github-pr-remediator` |
| `owe-agent-architecture-designer` | Bounded agent decomposition, deterministic steps, routing and risk architecture | Producing deployed agent code or assuming every function needs an LLM | `owe-agent-creator` |
| `owe-agent-creator` | Agent manifest, resource budgets, handoffs, tool policy and release stub | Authoring Agent Skills packages (use owe-skill-creator) | `owe-agent-tool-schema-engineer` |
| `owe-agent-tool-schema-engineer` | Typed connector capability schemas, input/output, auth, idempotency and risk classification | Granting permission merely because a tool exists in registry | `owe-policy-authorization` |
| `owe-agent-handoff-and-memory` | Handoff payload, resumability, context minimization, expiry and checkpoint ownership | Persisting secrets/PII indefinitely or losing approvals across handoffs | `owe-agent-execution-tracing` |
| `owe-agent-execution-tracing` | Traces, tool spans, handoffs, decision timing and loop diagnostics | Certifying business outcome from a successful trace | `owe-agent-evaluation-and-release` |
| `owe-agent-evaluation-and-release` | Agent-specific evaluation, canary, cost/latency, tool safety and rollback gates | Replacing full skill registry regression (owe-evaluation-lab) | `owe-evaluation-lab` |
| `owe-executable-statechart` | Transform accepted transition graph into executable guards, actions and invariant tests | Inferring source lineage or declaring regulatory promises | `owe-interactive-journey-canvas` |
| `owe-interactive-journey-canvas` | Interactive evidence-linked graph view with selection, filters, accessibility and stable IDs | Determining truth of edges from visualization geometry | `owe-graph-diff-review-workbench` |
| `owe-api-sequence-timeline` | Sequence diagram of UI/API/queue/DB calls with timestamps and latency gaps | Establishing customer-approved state contract | `owe-callgraph-assembler` |
| `owe-service-blueprint-bpmn` | Cross-human/team service workflow with handoff, timers and compensations | Generating machine statechart semantics | `owe-human-approval` |
| `owe-agentic-execution-map` | Visible agent decisions, tool invocations, guardrails and human gates | Treating agent workflow as the canonical customer journey | `owe-agent-execution-tracing` |
| `owe-graph-diff-review-workbench` | Graph-semantic diff, evidence change review and versioned approvals | Treating layout-only coordinate changes as customer behavior drift | `owe-human-approval` |
