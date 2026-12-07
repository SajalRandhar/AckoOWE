# Financially safe payment truth — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Resolve each attempt and order independently; source from gateway/provider records, bank/ledger as applicable, order/issuance systems and settlement/refund domain events.
2. Differentiate authorized, initiated, pending, captured, failed, settled, reversed, refunded, issued and document-accessible. Do not derive capture from a frontend success event.
3. Join by provider reference and approved business keys; detect discrepancies, callback lag and reconciliation lag without guessing a legal/customer entitlement.
4. Output mismatch classes and the exact authoritative source needed to settle each; mark disputed/unknown when provider and ledger conflict.
5. Never automatically charge again, refund, issue a policy or mutate a ledger. Route financial side effects to authorized systems and owners.
6. Test success + issuance pending, late duplicate callback, refund request with disputed capture, and failed transfer reconciliation.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
