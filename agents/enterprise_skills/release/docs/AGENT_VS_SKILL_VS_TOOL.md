# Agent vs Skill vs Tool — enterprise boundary

- **Agent:** runtime executor and investigator with task context, state and bounded decision authority. Examples: Discovery Orchestrator, Evidence Investigator, Remediation Operator, Outcome Verifier.
- **Skill:** portable focused procedural knowledge loaded by an agent on demand. 70 skills in this package; a single agent may use multiple.
- **Connector/Tool:** a platform-registered API capability with security, auth, rate limits, schemas, audit, version and side-effect semantics. Merely installing skills does not connect a service.
- **Policy:** centrally administered permission to use a specific capability on a specified resource and environment with an approval mode and expiry.
- **Workflow:** durable plan of specialist calls, reviews and effects; stores execution receipts independently of model context.

Use deterministic services for authorization, payment status, clocks and final-state checks. Use LLM assistance for flexible language interpretation, proposal and code investigation. Never model autonomous agents as substitute for business systems of record.

See [canonical semantics](CANONICAL_SEMANTICS.md) and [ownership matrix](OWNERSHIP_AND_HANDOFFS.md) for boundary decisions.
