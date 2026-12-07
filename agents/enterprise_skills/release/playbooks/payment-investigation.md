# Payments-first OWE orchestration playbook

1. `owe-investigation-router` receives PM's intent and SSO portfolio authorization.
2. `owe-journey-discovery` asks code, UI event, API, BigQuery, PostgreSQL/MongoDB and provider specialists to produce evidence with temporal correlation.
3. `owe-state-machine-inference` generates draft graph; `owe-evidence-provenance` classifies each edge.
4. PM/engineer review exceptions; normative obligations require business owner acceptance.
5. `owe-payments-state-reconciliation` flags captured-without-issuance and delayed callbacks; `owe-payment-duplicate-safety` checks retries.
6. `owe-root-cause-analysis` presents alternative explanations, impacted cohort and owner.
7. `owe-resolution-planner` proposes bounded action; `owe-policy-authorization` decides tools/actions allowed.
8. `owe-github-pr-remediator` drafts tests and PR, `owe-jira-orchestrator` opens linked issue, `owe-communications-agent` drafts safe update where authorized.
9. Human reviewers merge/deploy through their standard engineering controls; OWE cannot infer success from those effects alone.
10. `owe-outcome-monitor` verifies the customer-side authoritative issuance/document-access state and escalates remaining failures.

## Failure injection
Late webhook -> pending remains unresolved until authoritative proof; duplicate delivery -> no extra issuance; provider success but backend missing -> evidence-backed reconciliation; two separate attempts for same order -> retain both; DB unavailable -> unknown and no automated money effects.
