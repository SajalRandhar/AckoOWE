# OWE UI/UX, Agent Creation and Diagram Research — December 2026

This is an OWE original design synthesis from public official product/framework documentation, not copied third-party skill source. Evaluate licenses for any code, assets or registries imported in engineering.

## Product design learnings

- **Lovable:** Separate plan and build, use preview-first visual iteration, browser validation and Git sync; evaluate whether project knowledge/design systems and narrow edits reduce scope and rework. Source: https://docs.lovable.dev/features/agent-mode ; https://docs.lovable.dev/features/preview-toolbar ; https://docs.lovable.dev/features/browser-testing ; https://docs.lovable.dev/integrations/github
- **v0:** A design-system skill should adapt to component registries/tokens and trusted project references rather than recreate a brand by guessing. Source: https://v0.app/docs/design-systems-2 ; https://vercel.com/blog/working-with-figma-and-custom-design-systems-in-v0
- **shadcn/ui:** Registry components, inspect project configuration, preserve semantics and consistent design token usage. Source: https://ui.shadcn.com/docs/skills ; https://github.com/shadcn-ui/ui/blob/main/skills/shadcn/SKILL.md
- **Accessibility:** WCAG 2.2 AA goals and manual keyboard/screen-reader testing, not automated-only claims. Source: https://www.w3.org/TR/WCAG22/ ; https://playwright.dev/docs/best-practices

## Agent creation learnings

- **OpenAI Agents SDK:** Tool definitions, handoffs, tracing and approvals; policy authority stays server side. Source: https://developers.openai.com/api/docs/guides/agents/quickstart ; https://developers.openai.com/api/docs/guides/agents/guardrails-approvals
- **LangGraph:** Explicit state, deterministic+model paths, durable execution, interrupts and human gates; choose when workflow complexity justifies its runtime. Source: https://github.com/langchain-ai/docs/blob/main/src/oss/langgraph/overview.mdx
- **Agent Skills standard:** Portable SKILL.md, frontmatter, progressive disclosure, references/scripts. Source: https://agentskills.io/specification

## Diagram and state discovery learnings

- **React Flow:** Interactive graph editor with custom nodes, ports, keyboard interactions and rendering; semantic graph should remain server-owned. Source: https://reactflow.dev/
- **XState/Stately:** Statecharts, guards, actors and inspection; generate validated machine definitions from OWE evidence, not from analytics alone. Source: https://stately.ai/docs/xstate ; https://stately.ai/docs/inspector
- **Mermaid:** Textual state and sequence diagrams for interchange and human review. Source: https://mermaid.js.org/syntax/stateDiagram.html
- **bpmn-js:** BPMN for cross-team service blueprints and handoffs; documentation is separate from executable runtime. Source: https://bpmn.io/toolkit/bpmn-js/

## OWE reference stack recommendation

1. Visual shell: Next.js + React + Tailwind + approved component registry/design tokens. Use prototypes as a plan→build→preview→review loop, never auto-provision production from screenshots.
2. Journey canvas: React Flow consumes canonical Journey Graph JSON; Mermaid/sequence/BPMN exports are derived.
3. State semantics: XState-style statecharts only after validations; backend retains business source of truth and approval version.
4. Agent runtime: choose one supported orchestrator at a time; agent descriptions and skill manifests are runtime-agnostic. Gate tool access through separate capability registry.
5. UX QA: Playwright interaction checks, screenshot diffs, manual accessibility, simulated portfolio permissions and execution traces.

## Risk and licensing notes

- All integrated third-party dependencies and registries require internal legal/security/package review.
- OWE data and UI should distinguish *as-coded*, *observed*, *inferred* and *business-approved*.
- None of these skills have live permissions. All new artifact examples are synthetic.
