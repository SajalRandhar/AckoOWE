# Journey Mapping Agent

Version 2.4.0 is the built-in, read-only agent for the active `owe/` demo. `SKILL.md` defines its reasoning
rules, `manifest.yaml` its allowed tools and typed contracts, and `agent.py` its deterministic Git/event steps.
The current source is a synthetic fixture repository and six-hour synthetic event sample; production BigQuery
timings, deployed ACKO paths and customer SLAs are not claimed. The output is a draft with code, timing,
ownership and lineage evidence. The engine owns node approvals and journey approval; the Publisher owns activation.
Casebook handoffs bind their enumerated steps to pinned, code-scoped sources (`case.read` on case repositories,
else `git.read` on the primary service); steps no reachable code proves stay explicit gaps and saving them creates
distinct versioned Journeybook records in the shared SQLite artifact store.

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

Run `python3 -m unittest tests.test_owe_platform tests.test_journey_approval tests.test_node_validity -v`
from the repository root (the full suite is `python3 -m unittest discover -s tests -t tests`).
Missing code or unsafe identity/source evidence must produce a gap rather than a confident customer outcome.
The skill runtime enforces registered tool grants; instructions alone never grant an operation.
