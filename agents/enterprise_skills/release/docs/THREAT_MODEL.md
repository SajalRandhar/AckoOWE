# Security and operational threat model

**Key assets:** personal data, payment state, protected repositories, customer emails, production APIs, code review and regulator-relevant evidence.

**Threats:** prompt injection in repos/tickets, model hallucinated action, cross-customer identity merges, SQL exfiltration, replay with production effects, wrong recipient messages, overprivileged Git tokens, duplicate payment callbacks, PR supply-chain attacks, stale data and unauthorized escalation.

**Controls:** least privilege, fine-grained SSO ABAC, policy-as-code, signed connector manifests, read-only default, separate action approval and deployment, token vault, per-call budgets, sandbox execution, immutable audit, idempotency+outbox, dry-run SQL, branch protection/CODEOWNERS, recipient confirmation, purpose-bound redaction, data retention, safe model context and stop switches.

**Assurance:** verify denied operations never called the connector; verify PR does not merge without review; verify preauthorized low-risk actions remain within allowlist; verify all customer obligations with authoritative domain evidence; verify no secret/PII in exports.
