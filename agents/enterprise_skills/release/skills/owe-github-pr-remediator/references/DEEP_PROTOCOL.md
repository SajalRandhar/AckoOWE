# Reviewable code changes rather than auto-merge — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Confirm the defect with code, telemetry and reproduction before modifying any repo.
2. Select repo through service catalog and CODEOWNERS; require branch permission explicitly and create isolated worktree/branch in sandbox.
3. Minimize patch size, add regression test, lint, unit/integration checks, and static security review. Preserve source/provenance in PR body.
4. Open PR with trace ID, incident link, risk assessment, tested behavior, rollback and outstanding unknowns.
5. Do not bypass branch protection or merge/deploy. Even a “non-customer facing” change requires normal code ownership review.
6. After merge, refer deployment and customer recovery to downstream monitors; PR creation is not resolution.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
