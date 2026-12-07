# Typed capability contracts and approval gates — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Map tool name to bounded capability ID, input schema, output schema, environment, owner and effect classification.
2. Define auth scope, required SSO principal, data classification, max calls/cost and timeout; no wildcard repo/database grants.
3. Require idempotency/reconciliation for write operations and explicit approval mode for per-operation effect risk.
4. Test revoked identity, missing required fields, prompt injection inside tool output, retry after uncertain receipt and timeout.
5. Avoid exposing network connector just because an agent or skill references the tool; runtime registration is separate.
6. Log policy decisions, tool call requests and actual external effect receipts with same investigation trace.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
