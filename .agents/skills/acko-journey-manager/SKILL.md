---
name: acko-journey-manager
description: Run and review the ACKO OWE Journey Manager portal, including state approvals, recovery API and event catalog reviews, state writer lineage, and read-only case verification.
---

# ACKO OWE Journey Manager

Use this skill when reviewing a mapped journey or updating its review page. Start from the existing journey version and the requested product branch. Keep draft review, case evidence, and production activation separate. The page records local review decisions. Leave recovery execution and activation disabled during review.

## Open the review portal

From the AckoOWE checkout, run `python3 -m http.server 8000 --bind 127.0.0.1 --directory journey-manager` and open `http://127.0.0.1:8000/`. The built in motor draft and recovery catalog load from tracked files. GitHub and BigQuery credentials are only needed for separate evidence discovery and live case verification.

Select a problem and version, or import a mapping draft JSON. In **Draft review**, confirm the owner, complete the required evidence checks, and select **Record local review** on the state row. The completed row opens in **Approved states** with its owner, SLA, and evidence. Reopening the same version shows its saved approvals. **Review remaining states** returns to pending rows. The final state completes the version and **Approve version** stays disabled. Use a new version to change an approved state.

## Review the Recovery API & event catalog

1. In the selected problem version, open **Recovery API & event catalog**. For each candidate, inspect its purpose, side effects, trigger tier, pinned GitHub source, and open gates. Distinguish a status probe from an operation that can change the journey or publish an event.
2. Confirm an accountable owner and record **Owner/risk reviewed** or **Changes requested**. Commit authors are suggestions for the owner field. Record unresolved evidence or authorization in the open gates before proposing a capability.
3. Keep the catalog decision scoped to the review. It does not satisfy a state evidence check, advance the state, or grant permission to invoke the capability. An imported problem starts with an empty catalog until its recovery operations are mapped.

## Trace state writers and suggest owners

1. Open the journey draft and `journey-manager/README.md`. For motor, use `motor_payment_policy_draft.json` and `Motor_Payment_Policy_Journey.md`. Use the draft's exact state IDs.
2. Use the GitHub MCP to inspect reachable repositories under `ackotech`. Follow a state from its processor or event consumer to the service that persists it. Cite the repository, file, and pinned commit. A status enum, transition config, API client, or warehouse model can support the trace. Confirm the persistence call before naming a writer.
3. Distinguish the code that records the proposal state from the upstream system that produces the underlying outcome. For example, Proposal Builder can record `pi_scheduled` while the authoritative inspection scheduler is unresolved. Treat deployment, branch and external writer gaps as unverified.
4. Suggest owners from commits that touched the verified writer files. Deduplicate names, keep useful commit links, and offer manual entry. Commit history supplies candidates. A named human must confirm accountability.

## Map required evidence and classify APIs

- For each applicable state transition, list the conditions that prove readiness and the authorized read source for each. Include the API method and route when source backed, plus its owner, side effects, and verification gaps. Leave unknown bindings explicit.
- Put evidence checks in the state row. Keep recovery APIs and events in the action catalog. A checkbox attests that a reviewer checked evidence. Completing it must never call an API or publish an event.
- Tag financial operations and actions that could affect the customer experience as human only, subject to separate authorization. Treat unknown impact or an unbound route as blocked. Check handler behavior and downstream callbacks even for `GET` routes.
- Mark a capability AI eligible only if it is verified low risk, has no financial or customer experience impact, is bound and enabled in the intended environment, and is explicitly allowlisted for the journey version. Verify scope, retry and idempotency behavior, and audit evidence before proposing that designation. Leave the allowlist empty if no capability qualifies.
- Keep the next step blocked until all required evidence checks are complete and a named accountable owner approves. For a specific case, require fresh evidence for the applicable branch. An API response or event acknowledgement alone does not establish the outcome. Keep the customer deadline distinct from the recovery deadline.

## Verify a case when requested

Use the repo's guarded BigQuery and GitHub MCP connections. Keep the existing BigQuery dry run, byte cap, scope, and row limits. For an existing motor case, use `journey-manager/run_live_case.py --recheck-saved` from the repo root with the MCP environment active. Preserve case identity and original evidence. If a recheck matches zero or multiple rows, report that result rather than replacing the case.

Record what each source proves, the observation cutoff, and the successful BigQuery job link. PayIn capture does not establish a literal proposal `payment_done` state. A denied ledger read or a missing join key leaves issuance unverified. Report the access or linkage gap without treating it as proof of non-issuance. Warehouse refund status alone does not establish bank settlement. Keep case output, credentials, and private author snapshots local. Recovery stays disabled.

## Update the repository artifacts

- `journey-manager/state-writers.json` holds state writer references and gaps. Keep author suggestions in the Git ignored `journey-manager/owner-suggestions.local.json`.
- `journey-manager/state-api-checks.json` maps states to required checks and related catalog actions. `journey-manager/action-catalog.json` holds API and event evidence, risk, and trigger eligibility.
- `journey-manager/index.html` displays the review and enforces its local gate. Put live case results and job links in the Git ignored `journey-manager/live-case.local.json`.
