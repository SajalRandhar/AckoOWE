---
name: publisher
version: 1.0.0
title: Publisher
role: service
hld_box: Publisher
description: Compile an approved journey draft into an immutable, versioned workflow and activate it for the state machine. Use only after a Journey Manager approval exists.
maintainers:
  - Satya (Journey Manager & guardrail matrix)
autonomy: runs-on-human-approval
tools:
  - journey.read
  - journey.activate
outputs:
  - journey version (states, edges, index, hash, diff vs previous)
  - decision record
abstains_when:
  - No approval record is attached
  - Configuration validation fails or the draft's runtime sources are unverified for activation
guardrails:
  - Versions are immutable; a change creates a new version.
  - Activation requires an approval decision id from a named human.
---

# Publisher

Compiles the approved graph and activates it. The state machine replays existing source events
against the new version so customers already stuck are surfaced immediately.
Journey approval reviews the saved configuration and can be recorded before the runtime sources
are ready. The Publisher checks runtime readiness before activating the version for monitoring.

## Validation rules

1. Exactly one `start` state and at least one `success` state.
2. Every `start`/`step` state has a positive `sla_min` and an `owner`.
3. Every `exception` state has a `recovery_owner` and an SLA (human recovery window).
4. Every start, step and exception state carries a guardrail tier (`autonomous`, `assisted`, `restricted`). The
   tiers are locked into the version: changing them needs a new approval (maker-checker).
5. Every state is reachable from the start; every edge references known states.

## Output

`version`: id (`v<n>`), hash, states, edges, `index` (state id → state), `edge_ids`, approved_by,
approval decision id, and `diff` against the previous active version (changed SLAs, owners, kinds).
