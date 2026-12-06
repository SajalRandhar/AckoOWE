# Owner mapping: from stuck-check matrix to `owner_recommended`

The Analyst never invents an owner. Resolution order:

1. **Approved config first.** If `*_draft.json` (or an approved config
   referenced from it) carries an owner/fallback mapping, use it verbatim.
2. **Map §4 recommendations second.** The journey map's stuck-check matrix
   (§4) names suggested owner queues per state (e.g. *Payments Operations*,
   *Inspection Operations*, *Refund Operations*, *Motor Operations*, *human
   specialist*). Use the quoted row's queue; record the row in
   `stuck_matrix_row`.
3. **Otherwise `unresolved`.** Record which config gap prevents resolution
   (no approved mapping; map recommendations are not verified assignments).

## Escalation to `human specialist`

Always escalate to a human specialist (and set `escalation_reason`) for:

- `breach` class cases — financial recovery needs human approval.
- `money_moved_without_recorded_capture` — captured value without a recorded
  success.
- Conflicting or contradictory evidence (e.g. corroborated S0 plus a
  full-amount refund record).
- Cases outside the map's verified scope or with an unresolvable
  version/channel.

The Analyst recommends; the Supervision Agent assigns. A recommended queue is
not an assignment, and any recovery action requires a separately approved
capability held by the Doer, not the Analyst.
