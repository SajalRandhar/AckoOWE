# Controlled agent runtime design — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Specify mission, explicit non-goals, source authority, skills selection, tool capabilities, model/deterministic parts and evaluation owner.
2. Write manifest with max steps, tokens, time, external calls, memory duration, tenant scope and cancellation behavior.
3. Define typed handoff payload and resumable state; approvals must bind to action digest and expire.
4. Generate sandbox stub and held-out eval cases including prompt injection, permission revocation, retries and wrong-account side effect.
5. Trace tool decisions and actual external receipts as separate spans; avoid raw secrets and clinical/payment data in traces.
6. Promote only with independent owner review and rollback, never from a natural-language prompt alone.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
