# Git-backed technical discovery — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Resolve code search scope using portfolio-to-service catalog and pinned branch or SHA; store CODEOWNERS and current default branch but do not scan unrelated org repositories.
2. Enumerate route/controller/service and event-handler definitions with parser support when languages permit; grep matches remain candidates, not verified call edges.
3. Map endpoint/producer declarations to configuration, tests, error pathways and event schema evolution; avoid trusting README descriptions when code differs.
4. Correlate commit/release references with observed deployments and feature flags; never assume a merged branch was deployed to a specific cohort.
5. Mask literal secrets and PII; do not return full credential-bearing files to models or downstream skills.
6. Deliver reproducible source anchors: repo, commit SHA, file path, line range, symbol and evidence classification.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
