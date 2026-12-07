# BigQuery query/job observability — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Inspect authorized region-scoped INFORMATION_SCHEMA.JOBS_BY_PROJECT or approved export with retention and permissions noted. This is workload metadata, not customer transaction data.
2. Group normalized query hashes by user, label, service/job, time cadence, cost and read table set. Keep unknown hashes as unknown rather than collapsing them.
3. Exclude or separately reconcile SCRIPT parent/child jobs; distinguish queries vs loads, cached jobs, failures and scheduled pipelines.
4. Classify probable ad hoc, dashboard, scheduled dbt transformation, operational reconciliation and repeated diagnostics from time patterns, not only SQL text.
5. Sanitize or aggregate `user_email` before cross-team reports; apply purpose-specific ABAC to job metadata.
6. Suggest lineage edges to data owners but never assert those query patterns prove an app state was changed.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
