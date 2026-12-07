# OWE Skills Quality Audit — findings and remediation

**Release:** v1.1.0 (70 skill folders). **Scope:** content, routing, examples, YAML, JSON Schema, package integrity, sample graph renderer, sample data and connector templates. **Date:** 2026-12-05.

**Important:** This is a code/content-focused audit of a reference repository. We did not test paid API integrations, real GitHub/Jira/BigQuery permissions, enterprise SSO, deployed agents, live model behavior, clinical/financial rules, or production customer outcomes. Nothing here is claimed live or certified.

## Findings corrected in this release

| Severity | Finding | Resolution |
|---|---|---|
| High | 70 skills had broad overlapping descriptions and an orchestrator could select multiple owners for the same job | Added unique `scope_owner`, `non_scope`, handoff per skill, and a 70-row ownership matrix. |
| High | 50 original skill examples used `status: "complete \| partial \| ..."`, an invalid enum value | Replaced 70 output examples with valid single status and consistent envelope schema. |
| High | Existing sources conflated agent autonomy tiers L0–L4 with action risk | Added normative semantic contract, separate risk dimension and explicit per-effect runtime authorization. |
| High | Output shapes diverged: `artifact_ref` vs `artifact_refs`, `claims.text` vs `claims.statement` | Defined common JSON Schema and validated every embedded result example. |
| High | 20 diagram/agent skill handoffs could target themselves | Corrected self-handoff text and made explicit primary downstream owners. |
| Medium | One documentation file still declared only 50 skills; README implied original 50 were unchanged | Corrected docs and release descriptions to accurately reflect 70 updated assets. |
| Medium | Source statuses as_coded/as_observed and code_verified/runtime_observed were applied without consistent conceptual map | Added taxonomy/evidence mapping and explicit requirement for verified claim provenance. |
| Medium | Original QC tested only file presence; no anti-trigger, schema-example, or connector contract checks | Added deep validation, schema enforcement, negative tests and packaging verification. |
| Medium | Repeated boilerplate lacked clear skill-specific acceptance evidence | Added scoped task, no-go responsibility, unique quality gate and per-skill negative/denial tests. |
| Medium | Graph renderer risked ID collisions after export normalization and mishandled some label delimiters | Added export collision check and label sanitation tests. |
| Medium | Connector templates mentioned permission levels inconsistently | Clarified that these are UNCONNECTED placeholders; no skill grants access, Github PR not merge, DB/payment writes prohibited by default. |
| Low | Capitalization/typography (`oWE`, `Github Pr`) and stale examples | Corrected. |

## Domain overlaps intentionally kept as distinct skills

- **Investigation Router vs Skill Routing:** business investigation plan vs skill selection.
- **Journey Discovery vs State Machine Inference vs Executable Statechart:** overall scope vs model inference vs runtime semantics/tests.
- **Evidence Provenance vs Outcome Evidence Verification vs Outcome Monitor:** trust/citation vs domain fulfillment predicate vs longitudinal post-remediation monitoring.
- **GitHub Code Intelligence vs Callgraph Assembler vs API Contract Mapper:** code/owners vs code/runtime call edges vs interface meaning.
- **Process Mining vs State Machine Inference:** observed cohort variants vs candidate state/guard model.
- **Root Cause vs Resolution Planner vs PR Remediator:** diagnosis vs authorized proposal vs code change artifact.
- **Evaluation Lab vs Agent Evaluation and Release vs Test Generation:** global regression vs one agent deploy gate vs generation of test cases.
- **Skill Creator vs Agent Creator:** portable procedural instructions vs bounded executable agent manifest.
- **Design Friction vs UI Critic vs Accessibility Auditor:** telemetry diagnosis vs UX heuristic critique vs WCAG-oriented verification.
- **Graph Canvas vs Graph Diff Workbench:** visual interaction vs semantic review/approval.

## Checks run and their limitations

`validate_skills.py` performs static source and contract checks. Python `unittest` checks sample graph render behavior and schema/negative cases. The skills include textual scenario suites, but these are **not automated LLM/task-performance evals**; human and environment-dependent evaluations remain before deployment.

## Priority next steps for ACKO engineering

1. Assign technical owners and classify all 18 connector capabilities by actual environment and operation.
2. Record domain source-of-truth for payment capture/ledger/refund/issuance; create golden synthetic and permissioned redacted fixtures.
3. Exercise retrieval, source lineage and PR/Jira/email flows against sandbox identities; validate actual tool receipts.
4. Run trigger/anti-trigger quality across unseen tasks and adversarial traces before enabling side effects.
5. Carry out security, privacy, compliance, reliability, cost and SSO permission reviews separately.
