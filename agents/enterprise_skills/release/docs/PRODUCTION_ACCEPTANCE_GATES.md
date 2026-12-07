# Production acceptance gates (not yet satisfied)

**Gate 1 — Authoritative source mapping:** verified source owners and schema/version/retention for every connector; test unknown and delayed feeds.

**Gate 2 — Identity and privacy:** SSO/ABAC tests across tenant/portfolio, purpose constraints, read revocation and sensitive-data redaction.

**Gate 3 — Safe effects:** per-tool authorizer + idempotency/expiry/approval receipt and replay; denial must lead to zero tool calls.

**Gate 4 — Model behavior:** actual skill-trigger precision/recall; quality across held-out payments cases and multilingual transcripts; prompt-injection resistance and regression tests.

**Gate 5 — Domain semantics:** signed PM/ops/legal definitions of obligation and financial system-of-record predicates.

**Gate 6 — Live observability:** traces, incident on-call, rollback, action kill switch, data-quality and cost budgets.

**Gate 7 — Launch:** shadow/canary cohorts, human approvals and measured customer outcomes vs baselines.

No production certification can be asserted based on this static repository QC alone.
