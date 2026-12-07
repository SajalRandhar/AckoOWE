# Approving graph semantics, not pixels — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Match candidate and baseline nodes by stable semantic IDs with versioned source references.
2. Diff guards, outcomes, owners, authorities, evidence, release exposure and obligations; ignore layout-only differences.
3. Highlight changed payment/refund/issuance edges with explicit action risk and missing evidence.
4. Allow accept/reject/needs-evidence for authorized reviewers; approval binds exact graph revision and reviewed edge IDs.
5. Keep previous version immutable and retain why reviewer accepted or rejected each change.
6. Pause affected automation policies on unreviewed high-risk drift and route to incident review where needed.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
