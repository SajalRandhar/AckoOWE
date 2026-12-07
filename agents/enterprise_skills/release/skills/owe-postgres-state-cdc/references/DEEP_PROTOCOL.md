# Postgres state transition reconstruction — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Read schema, primary keys, status columns, transaction boundaries, triggers and authorized CDC/WAL metadata. Do not enable logical decoding without DBA approval.
2. Version state transitions by source transaction/LSN when available, occurred_at and recorded_at; account for replication delay.
3. Recognize a rollback or compensating transaction rather than treating each UPDATE as irreversible success.
4. Correlate state mutation with service request and payment attempt ID, not with timestamp proximity alone.
5. Distinguish old/new row snapshots according to available before-image capture. Missing before-image is an evidence gap.
6. Validate sample with late update, duplicate source stream and two concurrent attempts.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
