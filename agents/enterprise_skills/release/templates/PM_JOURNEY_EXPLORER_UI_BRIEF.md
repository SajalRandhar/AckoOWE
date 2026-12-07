# OWE Journey Explorer: Lovable/v0-style implementation brief

## Job-to-be-done
An authenticated PM opens a portfolio payment journey, asks to understand payment-to-issuance, and can review evidence for a discovered state transition without configuring every node.

## Mandatory screens
1. SSO/portfolio home: role-aware cards, unknown data coverage warnings, investigation entry point.
2. Investigation progress: activity trace and connector/source health; show blocked reads.
3. Interactive state explorer: semantic nodes, evidence drawer, as-coded/as-observed/approved layers, keyboard/table alternative.
4. Review drawer: accept/reject only within authorized scope; version and reason captured.
5. Fix proposal: Jira/PR diff and human approval, with outcome monitoring after merge/deploy.

## UI constraints
- Reuse installed component registry; do not invent ACKO branding.
- Provide loading, empty, incomplete, error and stale source statuses.
- Use provisional OWE tokens until design owner approves official palette.
- Test at 320, 768, 1440px; keyboard-only review and visible focus.
- Keep customer outcome separate from ticket status or PR status.

## Definition of done
A seeded payment case is discoverable, a clicked edge reveals pinned provenance, reviewer accepts a business rule and the model version changes without losing source history. All actions are sandboxed.
