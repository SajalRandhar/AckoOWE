# Reverse-engineering the customer journey — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Normalize the user objective into a **customer-visible start/end**, business transaction type, cohort, and exclusions; do not assume a single API spans the journey.
2. Discover only authorized repositories and identifiers relevant to the scope. Record repo/commit, UI route, frontend handler and known service owners.
3. Correlate instrumentation, service traces and persistence events by verified transaction and attempt IDs. Record exact joins and unmatched fractions.
4. Construct layered candidate journeys: as-coded possible transitions, as-observed transitions, and approved expectations. Never merge those evidence layers.
5. Identify fan-outs, callbacks, compensation flows, retries and recovery paths; mark absent sources and stale signals as unknown.
6. Present the initial draft as an editable visual model with an evidence pane. Request targeted PM/engineering acceptance only for disputed/obligation edges.
7. Persist graph/version and source snapshots; monitor subsequent release drift without overwriting an approved graph.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
