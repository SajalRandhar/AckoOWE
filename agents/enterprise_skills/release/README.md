# OWE Enterprise Skills Library — QC Release v1.1.0 (70 skills)

**Status:** repository-level QC reviewed and validated; reference assets only, NOT connected to ACKO production systems. Date: 2026-12-05. Skills follow Agent Skills SKILL.md format, with original OpenAI-inspired OWE-specific guidance.

OWE is a customer obligation and journey intelligence platform that **Discovers → Understands → Decides → Does → Proves**. It reverse-engineers code, UI/analytics events, APIs, DB/CDC and warehouse patterns; generates a versioned state graph; offers role-aware SSO workspaces; proposes and executes only authorized actions; verifies customer outcomes independently of ticket/PR/Jira closure.

**Core principle:** Source observations are not automatically customer entitlements. Keep as-coded, as-observed, inferred and business-approved obligations distinct. Payments is the first worked vertical.

## Inventory
- Exactly **70** SKILL.md files in `skills/<slug>/SKILL.md`, each with evaluator scenarios and optional OpenAI UI manifest.
- `18` **unconnected connector templates**, all explicitly UNCONNECTED and nonfunctional until enterprise provisioning.
- Typed JSON schemas in `contracts/`, a skills catalog in `catalog.json`, BigQuery metadata SQL examples, synthetic payments events, orchestrator and safety documentation, install and verification scripts.
- `owe-skill-creator` is the mandatory meta-skill for making future skills following OpenAI Skill Creator and Agent Skills standards.

## Start here
1. Run `python3 scripts/validate_skills.py`.
2. Review `docs/DECISION_LOG.md`, `docs/THREAT_MODEL.md`, `docs/AGENT_VS_SKILL_VS_TOOL.md`.
3. Configure **sandbox** connectors in a separately managed OWE runtime; do not put credentials in this repository.
4. Load `catalog.json`; route an authorized intent to the smallest set of relevant skills.
5. For payments use `playbooks/payment-investigation.md` and `examples/payment_events.csv`.
6. Install portable skills into a Git repository with `python3 scripts/install_skills.py --target /path/to/repo/.agents/skills`.
7. Bind tool calls to a central capability registry and enforce runtime authorizer on every request; human approval required by action risk.
8. Add real enterprise permissions, load testing, evaluation and controls before claiming production grade.

## Layout
```text
skills/<name>/SKILL.md                70 portable specialists
skills/<name>/references/SCENARIOS.md 70 eval descriptions
skills/<name>/agents/openai.yaml       UI metadata example
connectors/*.json                      capability templates, unconnected
contracts/*.schema.json                structured data contracts
sql/bigquery/*.sql                     warehouse job patterns, lineage, anomalies
examples/payment_events.csv            synthetic payment events
playbooks/payment-investigation.md     end-to-end orchestration
scripts/validate_skills.py             static content and packaging QA
scripts/install_skills.py              copy skills into target Git repo
```

## Skill groups
- **action:** 9
- **data:** 7
- **detect:** 11
- **discovery:** 12
- **foundation:** 9
- **meta:** 1
- **ux:** 8
- **agent:** 6
- **diagram:** 6
- **verify:** 1

## December 2026 extension: 20 UI/UX, agent architecture, and diagram skills

The library originated with 50 skills and a further 20. QC v1.1.0 updates **all 70** to shared contracts, ownership rules and stricter tests. The extension skills are:

**UI/UX (8):** `owe-ux-intent-to-spec`, `owe-design-system-architect`, `owe-persona-workspace-experience`, `owe-plan-build-preview-loop`, `owe-ui-design-critic`, `owe-accessibility-responsive-auditor`, `owe-browser-user-journey-tester`, `owe-design-to-code-remediator`.

**Agent creation and governance (6):** `owe-agent-architecture-designer`, `owe-agent-creator`, `owe-agent-tool-schema-engineer`, `owe-agent-handoff-and-memory`, `owe-agent-execution-tracing`, `owe-agent-evaluation-and-release`.

**State diagrams and agent workflows (6):** `owe-executable-statechart`, `owe-interactive-journey-canvas`, `owe-api-sequence-timeline`, `owe-service-blueprint-bpmn`, `owe-agentic-execution-map`, `owe-graph-diff-review-workbench`.

New artifacts: `contracts/interactive-graph.schema.json`, `contracts/agent-definition.schema.json`, `examples/*_graph.json`, `assets/OWE_PROVISIONAL_DESIGN_TOKENS.json`, `scripts/render_graph_artifacts.py`, `tests/test_graph_artifacts.py`, and `docs/UI_UX_AGENT_DIAGRAM_RESEARCH.md`. These are render-neutral examples, not connected production infrastructure.

Run `python3 -m unittest discover -s tests -v` and `python3 scripts/render_graph_artifacts.py examples/payment_transition_graph.json --out-dir output/generated-diagrams` to validate and generate example Mermaid/React Flow artifacts.


## QC v1.1.0 — breaking clarifications and compatibility

- All 70 skills have unique **exclusive job boundaries**, explicit anti-triggering guidance, named handoffs and a scenario for denial/absence of source evidence; see [Ownership Matrix](docs/OWNERSHIP_AND_HANDOFFS.md).
- Skill return envelopes use one JSON schema in `contracts/skill-result.schema.json`. Earlier mixed `artifact_ref` and `artifact_refs`, `text` vs `statement`, and pipe-separated status pseudo-values are normalized. Domain-specific primary artifacts remain separate. This is an **integration contract change** for any external consumers of v1.0 examples.
- Evidence classifications, journey graph statuses, payment proof states and autonomy-vs-risk distinctions are defined in [Canonical Semantics](docs/CANONICAL_SEMANTICS.md).
- `README_70_SKILLS` from earlier release and its `catalog.json` were snapshots, not an installed OWE platform. The new release is intentionally kept separate and versioned.
- Run `python3 scripts/validate_skills.py`, then `python3 -m unittest discover -s tests -v`. A green suite is **static/repository QC**, not integration, model fidelity, security audit, live database validation or production readiness.
- Read [QC Findings](docs/QC_FINDINGS_AND_REMEDIATION.md) and [Go-live Gates](docs/PRODUCTION_ACCEPTANCE_GATES.md) before deployment.

## What is not included
- No preapproved ACKO source-code access, private repository clone or tool credentials.
- No production API implementations or deployed agents. These are procedural skills + example contracts and tests, not an operational production application.
- No production customer data. Payment inputs are synthetic, and SQL templates require authorized project/region substitution.
- No guarantee of compliance or correctness without internal review, access controls and live validation.

## License and acknowledgements
OWE-authored content is provided as a source package for the user to review and license internally. Third-party projects are referenced with URLs only; no third-party code has been copied into the package.
