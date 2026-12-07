# Warehouse lineage with evidence boundaries — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Parse authored model SQL (SQLGlot/dbt manifest where available), and compare against JOBS referenced_tables and destination tables for observed workloads.
2. Distinguish table *reads*, writes, views, scheduled transformations and source-of-truth updates. BigQuery reads are not application mutations.
3. Track dbt model versions, partitioning, freshness, column-level mapping and the semantic layer where registered.
4. Add source reference and confidence per edge, disclose gaps when dynamic SQL, scripting or external connectors obscure lineage.
5. Preserve grain and many-to-many joins so contacts, payment attempts and claims do not inflate customer denominators.
6. Publish an explainable lineage map and SQL inspection recipe; never present inferred lineage as system-of-record proof.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
