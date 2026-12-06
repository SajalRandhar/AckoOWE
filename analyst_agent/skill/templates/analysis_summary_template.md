# Analysis summary: <journey name> — <run_id>

Status: retrospective analysis artifact; not an operational decision and not
an approved recovery instruction.

## Run overview

- Journey: <name> (journey dir: `<path>`)
- Mode: <retrospective | monitoring>
- Cohort: <window> — cutoff <cutoff, with timezone>
- Scoped journeys: <n>
- Map artifacts used: <links>

## Promise rollup

<Table copied from `promise_rollup.json`; at-risk and breach rows retained
even when zero.>

## Top blocked transitions

<Ranked table: blocked transition → case count → representative stuck-matrix
row → recommended queue.>

## Unresolved owners

<Cases where `owner_recommended = unresolved`, with the config gap responsible.>

## Evidence and limitations

<Per-figure provenance: results-file links; small-n caveats; proxy timestamps;
snapshot-latest semantics; negative-order exclusions; censoring. Observed
percentiles are not SLAs.>

## Config gaps

<Verbatim gaps from the map/config: unverified settlement source, unbound
probes, cost-guard-blocked history, missing owner mappings.>

## Handoff notes

- Primary handoff: [`case_findings.json`](case_findings.json) (schema_version
  <v>) for the Supervision Agent.
- Queue view: [`overdue_queue.csv`](overdue_queue.csv).
- The Analyst performs no assignment, alerting, or recovery.
