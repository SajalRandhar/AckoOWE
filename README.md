# ACKO OWE

> **OWE Journey Resolution (current build).** `./run-demo` starts the agentic platform at http://127.0.0.1:8776 with fixture discovery, local recovery and hosted model calls disabled.
> It opens on **Ask OWE**: describe a customer problem, and the Brief and live Source Discovery (BigQuery, Segment
> events, code, Source Atlas) run on their own — see [owe/discovery](owe/discovery/README.md). Then:
> source discovery → journey mapping → save in Journeybook → node approvals → journey approval → publish → state machine → Analyst →
> Supervision → Doer / human specialist → Code-Fix from Git → engineer approval → release → verified on customers.
> Every agent is a skill package in `owe/skills/` (SKILL.md + agent.py + evals). Read
> [the platform guide](docs/OWE_PLATFORM.md). The earlier Pulse/Trace workspace still runs with `./run-legacy`.

OWE is the selected Ackathon 2026 proposal for an enterprise product intelligence and customer obligation platform. The repository contains the platform foundation, a synthetic Pulse workspace, and a configurable example journey.

**Start here:** [Product scope](docs/PRODUCT_SCOPE.md) is the living record of confirmed direction, the proposed first build, open scope choices, and acceptance criteria. Update it when a decision changes; do not treat a proposal as an approved requirement.

Related records: [use cases](docs/USE_CASES.md) keep domain examples separate from platform scope; [repository architecture](docs/REPOSITORY_ARCHITECTURE.md) defines the required modular agent, memory, toolkit, and evaluation boundaries. [AGENTS.md](AGENTS.md) gives contributors the working rules.

The [Settings and access design](docs/SETTINGS_AND_ACCESS.md) documents approved model options, source connection requirements, and proposed OWE roles. The [platform design](docs/PLATFORM_DESIGN.md) tracks module responsibilities, implementation state, and review decisions. Use [deployment configuration](docs/DEPLOYMENT_CONFIGURATION.md) and [the environment template](.env.example) to set up Google Workspace and Bifrost.

The 4 December 2026 enterprise handover supplied the initial project context. Newer decisions made with the project owner take precedence over that handover. Historical reference architecture remains context, not a build instruction.

The [Enterprise Skills integration](agents/enterprise_skills/README.md) brings the 70-skill v1.1.0 catalog into OWE. Trace records which skills were considered and why, and Pulse stores its selected skill with the snapshot. Authenticated clients can inspect the catalog at `/api/skills`.

[Trace conversations](agents/trace_conversation/README.md) use the shared provider and model selector, support manual or automatic skill selection, and save questions, cited replies, and configuration in the employee's Trace history.

## Run the demo

From the repository root on macOS or Linux, with Python 3.11+ and Git installed:

```sh
./run-demo
```

## Journey agent skills

Standalone agent modules kept alongside the platform work (merged from `ag_dev`):

| Path | What it is |
|---|---|
| `analyst_agent/` | The **Analyst Agent**: `analyst_agent/skill/` is the reusable **journey-analyst** skill — in-depth read-only per-case analysis of a mapped journey — promise classification, blocked/overdue transitions, evidence attachment, owner recommendation — emitting the structured `case_findings.json` handoff for the Supervision module. `analyst_agent/monitor/` is the runtime for approved SLA monitoring: it calls verified Node status adapters, forecasts approved escalation deadlines from observed sub-node progress and Mapper timing history, records each assessment in SQLite, and serves the Supervisor a versioned JSON-Lines inbox |
| `supervisor_agent/` | The **Supervision Agent**: `supervisor_agent/skill/` is the reusable **journey-supervisor** skill — consumes analyst `case_findings.json`, builds one task per actionable case, resolves assignees via the approved owner mapping (draft-only until approved), tracks the recovery SLA, rechecks via approved probes, and reassigns/escalates; emits `task_ledger.json` / `assignment_queue.csv` / `escalations.json` / `recheck_log.json` under `supervisor_agent/runs/<run_id>_s/`. Orchestration only — no financial, issuance, provider or customer-facing actions |

- **Analyze a mapped journey:** invoke the **journey-analyst** skill (`analyst_agent/skill/SKILL.md`) with the journey and scope, e.g. *"analyze the motor payment journey for the 27 Nov cohort"*. Outputs land in `analyst_agent/runs/<run_id>/` and never modify the map; validate with `python3 analyst_agent/skill/scripts/validate_outputs.py analyst_agent/runs/<run_id>`. The Analyst identifies and recommends only — no assignment, alerting, or recovery.
- **Monitor an approved policy:** see [`analyst_agent/monitor/README.md`](analyst_agent/monitor/README.md) — `assess` a batch of S1 instances, run the `watch` worker once per approved journey version, and read the Supervisor inbox with `inbox`. Live reads need operator-controlled, side-effect-verified status bindings.
- **Supervise an analyst run:** invoke the **journey-supervisor** skill (`supervisor_agent/skill/SKILL.md`), with a generated Analyst run ID. Validate with `python3 supervisor_agent/skill/scripts/validate_outputs.py supervisor_agent/runs/<run_id>_s`. Tasks are assignments, not executed recovery actions; Doer/human specialists act under their own capabilities.
- **Map a new journey:** invoke the **journey-mapper** skill (`.cursor/skills/product-journey-mapper/SKILL.md`). Outputs land in `journey-maps/<slug>/` in the fixed artifact format; validate with `python3 .cursor/skills/product-journey-mapper/scripts/validate_outputs.py <dir>`.

Open [OWE Demo](http://127.0.0.1:8776), select a problem in **Pulse**, and choose **Start Trace**. The demo uses synthetic data and runs without credentials or a Python package install. It saves demo runs in `.owe/demo.sqlite3`. Pass a port to the launcher if 8776 is in use, for example `./run-demo 8876`.

For live access, follow the [deployment configuration](docs/DEPLOYMENT_CONFIGURATION.md) and supply the approved connections in the local environment or a deployment secret store. Install `requirements-platform.txt`, then run `python3 -m apps.workspace.server --env-file .env`.

The default model path uses [Bifrost](https://github.com/maximhq/bifrost). OWE uses the model-list behavior from the [Ackathon OpenCode guide](https://docs.google.com/document/d/1ukD6oDoFhLZNXW1KuDpI5RcWRQayHZMH/edit). Google sign-in verification uses [google-auth](https://github.com/googleapis/google-auth-library-python), tested at `2.63.3`, and credential encryption uses [cryptography](https://github.com/pyca/cryptography), tested at `49.0.0`.

## Repository research and reuse

For each difficult subsystem, actively search relevant GitHub repositories and official documentation before designing from scratch. Learn from strong implementations of graph editing, layout, code analysis, process mining, durable workflows, and policy enforcement. Record the exact repository and the part worth studying here; before adopting code or a dependency, check its current license, maintenance, security posture, API fit, and an OWE-specific proof of concept. External projects are design references, not evidence of how ACKO's systems behave or automatic technology choices.

The ACKO organization is [ackotech](https://github.com/ackotech). The project owner reports access to it. Access available to this workspace or a build agent must be verified separately before inspecting private repositories. The OWE workspace is hosted separately from the ACKO source repositories it reads.

For employee sign-in, OWE reviewed the [standalone Helix AI OAuth flow and callback configuration](docs/DEPLOYMENT_CONFIGURATION.md#standalone-helix-ai-reference). The deployed client must be approved for OWE.

Initial public research candidates, checked for repository identity on 4 December 2026:

| OWE problem | Repository to study | Candidate lesson; adoption status |
| --- | --- | --- |
| Portable specialist guidance | [agentskills/agentskills](https://github.com/agentskills/agentskills), [Agent Skills specification](https://agentskills.io/specification) | Adopted the portable `SKILL.md` format from the supplied OWE pack and the catalog-first loading pattern. Reference only, with no upstream code dependency. |
| Interactive journey canvas | [xyflow/xyflow](https://github.com/xyflow/xyflow) | Node and edge UI patterns; research candidate. |
| Trace diagram layout | [dagrejs/dagre](https://github.com/dagrejs/dagre/tree/496afb7f9b567f9c39cc83124f067ae30d3ffa31) | Adopted MIT 3.1.4 browser bundle with license notices. OWE uses it for layout and draws selectable evidence cards in the app. |
| Skill workflow diagrams | [Mermaid CLI 11.17.0](https://github.com/mermaid-js/mermaid-cli/releases/tag/11.17.0) | MIT. Used at generation time to render repository-authored workflows. The demo serves the resulting SVG images locally. |
| Automatic graph layout | [kieler/elkjs](https://github.com/kieler/elkjs) | Directed graph positioning; research candidate. |
| Source-code parsing | [tree-sitter/tree-sitter](https://github.com/tree-sitter/tree-sitter) | Incremental syntax trees for code discovery; research candidate. |
| Evidence-led source discovery | [morluto/rea at 57a33161](https://github.com/morluto/rea/tree/57a33161a36411c796049312045bd5a3dea0d265) | MIT. Adapted the question → inspection → cited evidence and coverage workflow in OWE's ACKO GitHub reader. |
| GitHub MCP code search | [GitHub MCP Server v2.3.0](https://github.com/github/github-mcp-server/releases/tag/v2.3.0) and [MCP Python SDK v1.30.0](https://github.com/modelcontextprotocol/python-sdk/releases/tag/v1.30.0) | MIT. OWE uses the official client over stdio and limits the server to `search_code`. Verified the release checksum and single-tool catalog on macOS. Private ACKO access needs an approved GitHub App installation. |
| Cross-file code discovery | [SCIP](https://github.com/scip-code/scip), [OpenRewrite](https://github.com/openrewrite/rewrite), [Joern](https://github.com/joernio/joern) | Candidate symbol, Java and code property graph adapters. The [discovery harness](docs/DISCOVERY_HARNESS.md) describes how to validate them. |
| Observed process discovery | [PM4Py](https://github.com/process-intelligence-solutions/pm4py) | Process-mining methods; research candidate. Its AGPL license needs explicit review before reuse. |
| Durable orchestration | [temporalio/temporal](https://github.com/temporalio/temporal) | Retry, timer, and workflow-state patterns; research candidate. |
| Journey agent orchestration | [LangGraph 1.2.25](https://github.com/langchain-ai/langgraph/releases/tag/1.2.25), [official workflow guidance](https://docs.langchain.com/oss/python/langgraph/thinking-in-langgraph), [MIT license](https://github.com/langchain-ai/langgraph/blob/main/LICENSE), [security advisories](https://github.com/langchain-ai/langgraph/security/advisories) | Evaluated 7 Dec 2026. Active maintenance and MIT fit; security advisories require release-specific review before dependency adoption. OWE adopts explicit state steps, durable draft state and content-bound human gates as patterns; the zero-install demo does not import LangGraph. |
| Shared agent artifact database | [PostgreSQL JSONB](https://www.postgresql.org/docs/current/datatype-json.html), [full-text search](https://www.postgresql.org/docs/current/textsearch.html), [SQLite WAL](https://www.sqlite.org/wal.html) | Evaluated 7 Dec 2026. PostgreSQL is the production target for indexed metadata, variable JSON and prose search. SQLite is adopted in the zero-install local demo at `.owe/studio/agent_artifacts.sqlite3`; one-writer WAL is a local concurrency limit. No external DB dependency or live production binding has been adopted. |
| Policy gate | [open-policy-agent/opa](https://github.com/open-policy-agent/opa) | Explicit policy decisions outside agent prompts; research candidate. |
| Source pattern analysis | [semgrep/semgrep](https://github.com/semgrep/semgrep) | Code-pattern rules and findings; research candidate. |

When a candidate is evaluated, update this table with the checked release or commit, practical fit, license decision, and whether OWE adopted, adapted, or rejected it. Add new candidates as the build exposes new problems.

The installed [product-journey-mapper skill](.cursor/skills/product-journey-mapper/SKILL.md) came from [SajalRandhar/AckoOWE](https://github.com/SajalRandhar/AckoOWE/tree/b46e0d68387c3f166ce7134bde1b7262e4b228ac/.cursor/skills/product-journey-mapper) at commit `b46e0d68387c3f166ce7134bde1b7262e4b228ac` (2026-12-04). No root LICENSE file was present in the inspected checkout. It is installed as reference material with no runtime dependency; the local validator change handles explicitly unobserved timings without fabricating percentiles.

For local Trace, OWE Engineering uses the official [GitHub CLI v2.106.1](https://github.com/cli/cli/releases/tag/v2.106.1) (MIT, macOS arm64 archive checked against the published SHA-256) as an optional read transport. See [local GitHub CLI setup](integrations/README.md#local-github-cli).
