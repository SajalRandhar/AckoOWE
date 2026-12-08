# Journey Mapping Agent

Version 2.5.1 is the built-in, read-only agent for the active `owe/` demo. `SKILL.md` defines its reasoning
rules, `manifest.yaml` its allowed tools and typed contracts, and `agent.py` its deterministic Git/event steps.
The current source is a synthetic fixture repository and six-hour synthetic event sample; production BigQuery
timings, deployed ACKO paths and customer SLAs are not claimed. The output is a draft with code, timing,
ownership and lineage evidence. The engine owns node approvals and journey approval; the Publisher owns activation.
Casebook state IDs help identify a unique entry path in pinned sources (`case.read` on case repositories,
or `git.read` on the primary service). The mapper traces the reachable code and drafts states with proof
and state-specific passive status probes. It records unsupported steps and missing probe coverage in
`source_gaps`. An unmatched or ambiguous path returns a source-gap result with zero nodes.

## Node validity policy v1

`validity.py` implements the owner-confirmed rule: a node is operational only with at least one bound proof
signal (code-verified event, linked warehouse source or live case source) **and** a composed verification curl.
`assess(node)` composes each node's `validity` block — verdict, operational definition ("proven by X; verify
via Y", or the case's explicit gap text), proof list, verification, and missing facts. `Engine.approve_node`
refuses a non-operational node with its own gap definition, and the Publisher's `validate` blocks the journey
while any state is not operational. The rule is versioned (`NODE_VALIDITY_POLICY` v1) and enforced in code.

## Fixture sources

- `motor-checkout-service` (`git.read`): the primary demo service.
- `acko-rto-vahan` (`case.read`): the synthetic, labeled RTO Vahan fixture a Casebook handoff binds to —
  a passive `GET /vahan/cases/{order_id}/status` probe, an idempotent `POST …/redrive`, a scoped
  `POST /vahan/auth/token` bearer-token issuance route (so the composed cURLs can name where their
  `$OWE_TOKEN` placeholder would come from; the platform never calls it), and fixture-prefixed
  event tables (`fixture.acko_rto_vahan.*`). It stands in for the real RTO integration and never claims live
  ACKO or Parivahan access.

Run `PYTHONPATH=tests python3 -m unittest tests.test_owe_platform tests.test_journey_approval tests.test_node_validity -v`
from the repository root (the full suite is `python3 -m unittest discover -s tests -t tests`).
Missing code or unsafe identity/source evidence must produce a gap rather than a confident customer outcome.
The skill runtime enforces registered tool grants; instructions alone never grant an operation.


Studio shows parameter sources for candidate bindings and withholds runnable commands until runtime
verification. The mapper records required path and body fields from the pinned handler. Case fields
come from the authorized case record, fixed recovery inputs come from the mapped action, and credentials
come from the operator's environment. Use the [Analyst status check](../../../analyst_agent/monitor/README.md#qualify-one-status-binding)
to validate an approved passive adapter with one request. Recovery qualification requires an approved
dry-run route or an authorized test case through the Supervisor.
