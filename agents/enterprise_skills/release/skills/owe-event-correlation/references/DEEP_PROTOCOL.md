# Identity-preserving event joins — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Prefer verified business keys: payment_attempt_id, order_id, policy_application_id, operation_id, trace_id; maintain source-specific validity and cardinality.
2. Report event-time vs ingestion-time distributions, window bounds, out-of-order percentages and unmatched event counts.
3. Never equate shared phone/email to a unique customer; ambiguous identity links go to human review.
4. For each proposed correlation emit source event references and the exact join key/path and confidence explanation.
5. Model duplicate webhook messages as repeated delivery of one logical event, not proof of two captures.
6. Run counterexamples with two attempts on one order and two family members sharing a contact endpoint.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
