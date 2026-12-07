# From candidate flow to executable, versioned statechart — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Import reviewed graph into explicit machine context, states, events, guards and actions; retain original evidence refs.
2. Do not compile inferred unknown transitions into production effects. Mark them as review-only or block activation.
3. Check unreachable/illegal transitions, timeout paths, concurrent transitions, idempotent late callbacks and compensation.
4. Generate simulation fixtures asserting expected behavior; run identical input under pinned version for deterministic comparison.
5. Separate pure transition calculations from effect adapters; effect execution must go through policy authorizer.
6. Expose a diagram and machine-readable statechart, avoiding visual geometry as canonical state.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
