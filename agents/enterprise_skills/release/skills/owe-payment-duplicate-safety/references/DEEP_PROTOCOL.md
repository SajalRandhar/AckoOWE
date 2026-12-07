# No double financial effects — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Define idempotency domains separately for payment capture, refund, policy issuance and customer notification.
2. Require stable attempt/order/provider logical keys; replayed transport events must reuse the original logical event identity.
3. Validate existing effect receipts and reconcile uncertain provider outcomes **before** any retry.
4. Alert on conflicting callbacks rather than settling by “last write wins.”
5. Include concurrent attempts, delayed callbacks and reversal-after-issuance scenarios with state-specific expected outcomes.
6. Escalate anything that requires a new payment/refund/issuance operation to independent domain approval.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
