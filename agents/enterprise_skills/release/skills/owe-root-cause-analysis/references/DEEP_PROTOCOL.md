# Evidence-backed competing hypotheses — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Define precise symptom and impacted cohort. Differentiate customer harm, operational failure and observability gap.
2. Build at least two plausible competing causes and observable falsification criteria; avoid single-cause premature closure.
3. Correlate versioned releases, flags, error-rate shifts, API traces, DB mutations and support patterns with proper denominators.
4. For each hypothesis state what evidence supports/refutes it and which source is inaccessible or stale.
5. Stop at diagnostic conclusion; hand actionable hypotheses to planner with confidence and rollback constraints.
6. Verify whether a fix altered underlying state and not merely a log string or ticket status.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
