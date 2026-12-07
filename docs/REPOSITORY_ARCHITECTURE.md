# OWE Repository Architecture

**Status:** Required engineering structure, adopted from the project owner's 4 December 2026 direction. The exact programming language and framework remain open. Create concrete modules when their implementation starts; avoid empty directories kept only for appearance.

## Module map

```text
apps/             User-facing app, API, and worker entry points
core/             Domain-neutral investigation, graph, orchestration, policy, and verification logic
agents/           Versioned capability definitions, instructions, schemas, and evaluations
integrations/     Source readers and side-effect adapters behind typed capability contracts
domains/          Payments and later domain-specific mappings, fixtures, rules, and views
memory/           Schemas and policies for durable records and scoped retrieval
tests/            Contract, fixture, integration, safety, and end-to-end tests
docs/             Product scope, use cases, decisions, architecture, and runbooks
```

The shared platform belongs in `core/`, `agents/`, `integrations/`, and `memory/`. A payment journey belongs in `domains/payments/`; adding Renewals or Claims should add a domain module and reuse the platform contracts. `apps/` composes modules and exposes interfaces; it should not own the business rules. Use clear package boundaries even if the first implementation runs as a modular monolith.

## Agent capability package

Each implemented agent capability should own a small, reviewable package such as `agents/journey_mapping/` containing:

- `manifest.yaml`: purpose, owner, version, input/output schema refs, permitted tools, scope, timeout, and failure mode.
- `instructions.md`: task-specific reasoning guidance, evidence rules, abstention conditions, and output expectations. Instructions are versioned but are **not** permission enforcement.
- `schemas/`: typed request, result, error, and evidence contracts shared with the orchestrator.
- `evals/`: gold cases, counterexamples, prompt-injection cases, and expected decisions.

Agent names describe responsibilities, not independent long-running LLM services. Deterministic parsers, state compilers, timers, policy gates, and verifiers remain ordinary code. The orchestrator owns the durable workflow and delegates bounded work.

The [Enterprise Skills library](../agents/enterprise_skills/README.md) supplies reusable specialist guidance and versioned ownership boundaries. The application composes a catalog with explicit handler bindings. `core/skill_routing.py` selects among the capabilities available for the workflow and records the decision in Trace activity or a Pulse snapshot. Skill selection and tool authorization are separate checks.

### Agent model selection

**[USER DECISION]** Model setup is a required step for every new agent. Use the shared `apps/workspace/static/model-selection.js` selector on every agent creation screen. Show two controls in order, **Provider** and **Model**. Provider lists the workspace-enabled providers the creator has connected. Model lists the options for that provider and reloads when the provider changes. Initialize the selectors with the creator's saved default. Offer key setup if no provider is connected.

On creation, validate `provider` and `model` through `ModelAccess.validate_selection` for the authenticated creator. Persist both IDs on the agent version. Each agent can use its own pair, and changes to the creator's personal default apply to future setup. Recheck the pinned pair against the authorized runner's available key before dispatch. If the pair becomes unavailable, show that setup needs attention and require an explicit replacement. Store no keys in the agent definition. Deterministic toolkit steps run as ordinary code within the agent.

Acceptance requires creating two agents from the same account with different model selections, rejecting a mismatched or unavailable pair at the API, and confirming that changing the personal default leaves both saved agent versions pinned. The shared selector and validation are implemented in Settings and model dispatch. User-created agent definitions and their persistence are a future module.

## Toolkit and action boundary

`integrations/` is the toolkit. Source readers expose minimum-necessary, read-only operations by default. Action adapters expose separately registered capabilities such as `git.create_pr`, `jira.create_issue`, and approved notifications. Every adapter declares its resource scope, argument schema, side effects, authorization, idempotency behavior, timeout, reconciliation read, receipt schema, and test double. A model cannot call an arbitrary URL, shell command, SQL statement, or repository name as an unregistered capability.

Policy checks run in code at dispatch time with the current identity, environment, target, exact arguments, policy version, approval, and kill switch. Store an action intent before dispatch, reconcile uncertain outcomes before retry, and require fresh source evidence after an action. Creating a PR is distinct from merging or deploying it.

## Memory and evidence

Runtime memory has three layers:

1. **Run context:** bounded evidence and state for the current investigation; it can be reconstructed from durable records.
2. **Durable operational memory:** versioned graph, source snapshots, investigations, actions, approvals, receipts, obligations, and audit events in an authorized store. This is the system of record.
3. **Curated knowledge:** reviewed mappings, source authority rules, playbooks, labeled incidents, and evaluation fixtures. Promotion into this layer requires provenance and approval.

The repo holds schemas, retrieval policy, instructions, synthetic fixtures, and migrations. It must not hold production customer records, credentials, raw gateway payloads, or an agent's ephemeral chat history as the only record of a decision. Retrieval must preserve source permissions and revisions; retrieved text cannot grant tool access or approve policy.

The shared artifact store uses a stable kind/identity/name, immutable version numbers, status, content digest and
versioned payload. The local demo implements this in `owe/storage/` with SQLite. A multi-user deployment should
use PostgreSQL for the same contract: indexed typed metadata, JSONB for variable agent outputs and native text
search for reviewed prose. Large binary evidence belongs in an approved object store with refs in the database.
Database rows do not grant agent permissions; tenant, portfolio and source authorization must be checked by the
runtime at each read and write. The production adapter and migration remain to be implemented and reviewed.

## Dependency and testing rules

- Research existing implementations for each hard subsystem and keep the candidate links and adoption decisions in the root README. Prefer a small verified integration or adapted pattern when it fits the contract; do not import a repository wholesale because it looks similar.
- `domains/*` may depend on `core` contracts; `core` must not import a specific domain's business rules.
- `agents/*` may use only manifest-listed toolkit operations; adapters never infer approval from an agent instruction or source document.
- Version public contracts and journey definitions. Persist the versions used by each investigation, instance, action, and verification.
- Test state and identity correlation, out-of-order events, stale sources, duplicate side effects, uncertain receipts, approval bypass, and outcome proof. Keep realistic synthetic fixtures beside the domain that owns them.
- Add a module README and an owner when code is added; document its contract, commands, data boundary, and failure behavior. Keep root-level files limited to project entry points and shared tooling.

## Initial build order

Start with shared contracts and payment fixtures, then the discovery/graph pipeline, then bounded agents and action adapters, then the experience app. Create the directory and its tests as each module starts. This sequence is an implementation proposal; the modular boundaries and safety rules above are standing requirements.
