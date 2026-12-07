# OpenAI-informed skill authoring and lifecycle — OWE deep protocol

This protocol is scoped to synthetic fixtures and approved, versioned enterprise sources. The connector itself may remain unconnected.

1. Search existing 70-skill catalog for overlapping responsibility before creating a new file. Prefer enhancing an existing owner over adding a near-duplicate.
2. Define an explicit trigger and anti-trigger, narrow output contract, source and owner, and eval fixtures before drafting.
3. Follow current Agent Skills frontmatter/progressive-disclosure practices; keep deep examples in references, deterministic work in scripts.
4. Do not embed connector credentials, IAM authority or operational secrets; name capabilities only, controlled by runtime.
5. Write positive/negative/adversarial/permission-denied/partial-data tests, plus objective grading for domain claims.
6. Run structural validator and compare trigger accuracy and behavioral evals against prior version; publish via PR with owner review.

## Acceptance checklist

- The primary artifact validates against its declared type and shared result envelope.
- Every observed or approved assertion has evidence and a source version.
- Denied/expired approval leads to zero external side effects.
- Unavailable sources are explicit unknowns and no customer outcome is claimed without authoritative proof.
