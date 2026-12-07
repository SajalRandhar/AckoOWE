# OWE Design, Agent Creation & Graph Intelligence — 20-skill Extension

**Release:** 2026-12-05 | **Library:** 70 total (original 50 unchanged) | **Status:** reference-only until OWE tool connectors are provisioned.

## Design foundation

This extension translates proven product patterns into OWE-native capabilities: Lovable-style plan/build/preview, v0/shadcn-style design-system portability, WCAG and browser-based validation, XState-style state semantics, React Flow graph canvases, sequence/BPMN exports, and governed agent creation plus runtime tracing. It is original OWE implementation guidance, not a license to or an integration with those vendors.

## Skill catalog

| ID | Skill | Category | What it produces |
|---|---|---|---|
| OWE-SK-051 | `owe-ux-intent-to-spec` | ux | Use when a user asks OWE to design a new customer journey investigation or persona workflow from a plain-language goal. |
| OWE-SK-052 | `owe-design-system-architect` | ux | Use for OWE app themes, component libraries, visual consistency audits and new surface generation. |
| OWE-SK-053 | `owe-persona-workspace-experience` | ux | Use when building OWE SSO homepages, portfolios, decision views or cross-persona navigation. |
| OWE-SK-054 | `owe-plan-build-preview-loop` | ux | Use when an OWE user asks AI to create or iteratively modify a UI, widget or workflow screen. |
| OWE-SK-055 | `owe-ui-design-critic` | ux | Use when reviewing screens, generated frontend output or usability feedback. |
| OWE-SK-056 | `owe-accessibility-responsive-auditor` | ux | Use for release QA on UI pages, graph canvases, modals, forms and approval workflows. |
| OWE-SK-057 | `owe-browser-user-journey-tester` | ux | Use when validating implemented OWE UI flows on permitted test environments. |
| OWE-SK-058 | `owe-design-to-code-remediator` | ux | Use when a design defect has a reproduced case and approved repo scope. |
| OWE-SK-059 | `owe-agent-architecture-designer` | agent | Use when decomposing a new end-to-end automation or reviewing agent architecture. |
| OWE-SK-060 | `owe-agent-creator` | agent | Use when implementing or modifying a specialized OWE agent, including code-driven agents. |
| OWE-SK-061 | `owe-agent-tool-schema-engineer` | agent | Use when adding or altering agent-accessible connectors, tool schemas or capability registry entries. |
| OWE-SK-062 | `owe-agent-handoff-and-memory` | agent | Use for long-running OWE investigations, specialist routing or interrupted workflows. |
| OWE-SK-063 | `owe-agent-execution-tracing` | agent | Use when OWE agent workflows are slow, wrong, looping or behaving unexpectedly. |
| OWE-SK-064 | `owe-agent-evaluation-and-release` | agent | Use when promoting an agent version, changing model/tool/skill or approving more autonomy. |
| OWE-SK-065 | `owe-executable-statechart` | diagram | Use when OWE needs executable state semantics for a customer or payment journey. |
| OWE-SK-066 | `owe-interactive-journey-canvas` | diagram | Use when implementing the OWE Journey Explorer, state map, incident graph or clickable API lineage viewer. |
| OWE-SK-067 | `owe-api-sequence-timeline` | diagram | Use for payment deep dives, cross-service RCA, API lineage or delayed callback explanation. |
| OWE-SK-068 | `owe-service-blueprint-bpmn` | diagram | Use when PM, Support, Design or Ops needs a cross-team operational workflow with human gates. |
| OWE-SK-069 | `owe-agentic-execution-map` | diagram | Use when architects or incident responders need an OWE agent orchestration diagram or live execution graph. |
| OWE-SK-070 | `owe-graph-diff-review-workbench` | diagram | Use when reviewers need to approve, dispute or roll back inferred state transitions or agent flow changes. |

## Three integrated OWE journeys

### A. PM asks OWE to build a better payments experience

`owe-ux-intent-to-spec` → `owe-persona-workspace-experience` → `owe-design-system-architect` → `owe-plan-build-preview-loop` → `owe-browser-user-journey-tester` → `owe-ui-design-critic` → `owe-design-to-code-remediator` (PR only when authorized).

### B. Engineering asks OWE to trace a late payment callback

`owe-journey-discovery` (existing) → `owe-executable-statechart` → `owe-api-sequence-timeline` → `owe-interactive-journey-canvas` → `owe-graph-diff-review-workbench` → human acceptance. All transitions refer to immutable evidence.

### C. OWE detects a repeatable issue and proposes a doer workflow

`owe-issue-taxonomy` (existing) → `owe-agent-architecture-designer` → `owe-agent-creator` → `owe-agent-tool-schema-engineer` → `owe-agent-handoff-and-memory` → `owe-agentic-execution-map` → `owe-agent-execution-tracing` → `owe-agent-evaluation-and-release`; no independent agent may self-authorize tool access.

## Production vs demo

| Area | Reference pack provides | Team must implement/configure |
|---|---|---|
| UI | Skills, provisional tokens, design guidance and test procedures | Actual Next.js components, SSO, data views and WCAG review |
| Graph canvas | Canonical JSON examples, Mermaid & React Flow export script, validators | Dynamic layout, React Flow UI, export service and back-end graph API |
| Statechart | Evidence and statechart guidelines | Proven payment source events, XState integration and human business approval |
| Agent creation | Manifests, tool policy guidance and test cases | Selected runtime, tool registry, secrets, checkpoints and production controls |
| Testing | Python graph tests and scenario descriptions | Browser-based Playwright/AXE/manual test automation and full end-to-end evaluation |

## First implementation recommendation

Build interactive **Payment Journey Explorer** with evidence side panel, source verification badges, business/engineering/design tabs, approval drawer, and one proposed PR flow. Run investigation under a production-like scoped sandbox, not live customer payment write access.

## Commands

```sh
python3 scripts/validate_skills.py
python3 -m unittest discover -s tests -v
python3 scripts/render_graph_artifacts.py examples/payment_transition_graph.json --out-dir output/generated-diagrams
python3 scripts/render_graph_artifacts.py examples/agent_workflow_graph.json --out-dir output/generated-diagrams
```

## External source review

See `docs/UI_UX_AGENT_DIAGRAM_RESEARCH.md` for links and open-source licensing considerations.
