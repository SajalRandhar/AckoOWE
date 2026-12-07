# API, webhook and event semantics — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Discover OpenAPI/AsyncAPI/protobuf or source-level event schemas and identify authoritative owner and version.
2. For each endpoint record request/response types, status codes, timeout budget, retries, idempotency, causal IDs and side-effect claims.
3. Label `202 Accepted` / HTTP `200` webhook acknowledgements as transport effects, not payment capture or policy issuance.
4. Record consumer offsets, dead letters, processing lag and duplicate delivery expectations for async calls.
5. Create source-linked API/DB/queue sequence with known missing spans and confidence per edge.
6. Block inferred writes from exposure as available runtime capabilities until enterprise tool catalog review.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
