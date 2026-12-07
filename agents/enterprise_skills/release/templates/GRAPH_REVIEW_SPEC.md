# OWE Graph Artifact Review Brief

The canonical JSON is semantic source-of-truth, while Mermaid, React Flow and BPMN are projections.

For every node and edge collect: stable ID, type, label, source ref, source version, observed_at/known_at, customer transaction key and classification (`as_coded`, `as_observed`, `business_approved`, `inferred`, `unknown`).

For every proposed graph mutation require: baseline graph hash, suggested diff, referenced evidence, reviewer scope, acceptance decision and the affected automation policy.

High-impact payment branches require explicit guards and human review. A payment click cannot prove capture. Issuance missing does not imply failed money movement without ledger proof. Approval of model semantics never bypasses execution policy.

Diagram checks: reachable states, missing edges, duplicate IDs, actor permissions, document-access alternative, keyboard/table navigation, large graph clustering and unknown source visibility.
