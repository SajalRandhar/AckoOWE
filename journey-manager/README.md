# Journey Manager

The Journey Manager is the human review and approval gate between the Journey Mapping Agent's draft and an activated journey. It verifies proposed states, transitions, evidence, customer and recovery SLAs, accountable owners, and the action plan. A workflow version stays inactive until every required gate is approved.

This folder contains:

- [`motor-payment-policy-review.json`](motor-payment-policy-review.json): manager review copy generated from the inactive motor draft. All decisions start as pending; candidate owners are not treated as assigned owners.
- [`action-catalog.json`](action-catalog.json): source-linked API and event candidates relevant to motor payment-to-policy recovery, with criticality, candidate accountable role, trigger mode, and verification gaps.
- [`state-writers.json`](state-writers.json): motor state writers, pinned ACKO Tech source links, and unresolved upstream writers. The optional, Git ignored `owner-suggestions.local.json` supplies commit author suggestions. Owner fields also accept manual entry.
- [`state-api-checks.json`](state-api-checks.json) maps required evidence checks and related recovery APIs to each state. Checkboxes record manual review of evidence from an authorized source. The local review marks a state ready only when a named owner is approved and every required check is complete. The offline walkthrough uses the same gate.

An AI eligible tag requires a low risk API with both `impact.financial` and `impact.customer_experience` verified as `none`, a deployed and enabled binding, and explicit approval in the allowlist. The current catalog has no such entries. Recovery APIs remain separate from the required evidence checks.
- [`index.html`](index.html): local, browser-only review prototype. Approvals are stored in that browser's `localStorage`; they are not identity-verified or production approvals.

## Review workflow

1. **Review the draft.** Confirm journey scope, the actual product/version branch, each state and transition, and source evidence. Missing or conflicting evidence stays `unknown` and blocks approval.
2. **Set service levels.** Approve the customer promise, each step deadline, the separate refund-completion deadline, and a separate recovery-task deadline. Observed percentiles are evidence for discussion, not SLAs. Retries never reset either clock.
3. **Assign accountable owners.** Replace each role recommendation with a named, authorized owner and fallback. The Journey Manager cannot approve an unassigned action owner.
4. **Review every action contract.** Confirm exact deployed route/event, service/environment, principal, request scope, side effects, prerequisites, duplicate/idempotency behavior, timeout/retry behavior, rollback or reconciliation, and fresh post-action evidence. A source-code route is a candidate, not production authorization.
5. **Set the trigger tier.** Critical or high-risk actions are human-trigger only after separate service-owner and policy authorization. A low-risk AI self-trigger requires a specific, registered capability that is bounded, idempotent, reversible, logged, and independently verified as deployed. No capability inherits permission from another action.
6. **Activate an immutable version.** Record reviewer identity, decision, timestamp, evidence refs, and version. Any change to state logic, owners, SLA, route, or risk policy creates a new version and requires review again.
7. **Supervise each recovery case.** The queue shows blocked state, last fresh evidence and timestamp, original customer deadline, recovery deadline, action, owner, criticality, and trigger mode. The owner approves the assignment. A human owner triggers a human-only action through their existing authorized channel; an eligible low-risk AI action may self-trigger only when pre-approved on that workflow version. OWE does not run any actions in this prototype.
8. **Require evidence and owner approval to advance.** A response code or event acknowledgement is not completion. Re-read approved authoritative sources, verify the expected state and freshness, attach the evidence reference, and wait for the assigned owner to approve completion. Only then unblock the next state. On failure, uncertainty, stale evidence, or missed recovery deadline, keep the current step open and escalate.

## Initial motor review status

The review is intentionally **not approvable for activation yet**. Source discovery identifies candidate routes, but base URLs, deployed versions, exact environment bindings, caller permissions, operational owners, and some route side effects remain unresolved. The current review packet therefore leaves all state, SLA, owner and action decisions pending. The AI self-trigger allowlist is empty.

The source-backed candidate inventory is scoped to the motor journey in [`Motor_Payment_Policy_Journey.md`](../Motor_Payment_Policy_Journey.md). The retail-health journey has no verified operational API/event recovery bindings yet; do not copy motor routes into health.

## Run the webpage from a fresh checkout

Install Git and Python 3, then run:

```sh
git clone --branch satya-dev https://github.com/SajalRandhar/AckoOWE.git
cd AckoOWE
python3 -m http.server 8000 --bind 127.0.0.1 --directory journey-manager
```

Open [Journey Manager](http://127.0.0.1:8000/). The motor draft and catalog are included in the checkout. They load without BigQuery, GitHub credentials, or dependency installation. The local live case and private commit-author suggestions are optional. The owner fields accept manual entry.

Select a problem and version, or import a Journey Mapping Agent JSON draft with an ID, version, states, and evidence for each state. The built in motor draft includes its mapped API checks. Imported drafts start with a source evidence check for each state and identify unmapped API bindings. Confirm an owner and complete the required checks, then select **Record local review** on the state row to save its approval. Enter any applicable journey deadlines in the draft before completing the last state.

The **Approved states** tab shows completed states, their accountable owners, SLAs, and evidence. Selecting a version with any approved state opens that tab. Use **Review remaining states** to return to its draft. The final state review completes the version automatically, so **Approve version** stays disabled. Changes to an approved state require a new version. Drafts and approvals persist in the current browser. The prototype has no shared approval store or production publisher.

In **Recovery API & event catalog**, open the source links and open gates for an entry. Confirm the owner, select **Owner/risk reviewed** or **Changes requested**, and click **Record local review**. The catalog records a local review decision for the selected version. API calls, event publishing, and state advancement remain separate. For the reusable review instructions, see the [Journey Manager skill](../.agents/skills/acko-journey-manager/SKILL.md).

From the repo root, with the MCP dependencies installed and BigQuery ADC available, run `mcp-server/.venv/bin/python journey-manager/run_live_case.py`. This uses the MCP byte cap and a two-day proposal creation window. Use `--proposal-only` for a partial trace when the policy ledger is unavailable. The page displays the BigQuery job, the pinned proposal source, and at most one result without customer identifiers or amounts. The result file is local and ignored by Git. The page stores demo review clicks in browser-local storage and sends no ACKO requests or events.
