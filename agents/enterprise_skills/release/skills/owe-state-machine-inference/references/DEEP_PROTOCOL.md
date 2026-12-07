# Semantic state inference — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. List actual identity grains: customer, policy application, order, payment attempt, captured payment, refund, settlement and service job. Do not collapse attempts into orders.
2. Mine status values and write paths from code, DB/CDC and event logs. Classify terminal, transient, retryable, timeout and compensating states separately.
3. Represent guards as deterministic predicates referencing typed fields. Record missing bindings instead of inventing expressions.
4. Allow cycles (retry) and concurrent activity (callback + polling), while deduplicating authoritative payment effects per business key.
5. Keep states distinct from UI labels or analytic events; a success page does not prove capture.
6. Include unreachable, missing, contradictory and out-of-order transitions as review items.
7. Test whether late callback after retry creates a safe route to reconciliation instead of issuing twice.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
