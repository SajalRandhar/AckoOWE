# Document and change-stream semantics — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Check MongoDB deployment/authorization and change-stream availability, collection scope, resume token retention and preimage configuration.
2. Record operationType, documentKey, namespace, clusterTime and updateDescription; distinguish partial updates from full replacement.
3. Avoid assuming a missing preimage means the field was absent before the change.
4. Treat resume token expiry and reconnect as source coverage gaps needing resnapshot/reconciliation.
5. Map nested document changes to business transaction and service-owned state; note schema-version differences.
6. No direct writes to payment, medical or policy-state collections via investigation skills.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
