# Session notes (compact, newest first)

Keep this file short. Append a new dated entry each time a conversation is compacted.
Facts only; mark unverified items as such. Never store keys, tokens or customer data here.

## 2026-12-08: Node validity v1, amenable guardrail tiers, vahan token route

**Owner asks:** make nodes practical (a node is approvable only with a bound proof signal and a composed
verification curl); the guardrail tier picker must be amenable ("I can't change the access to api action…
I can change to autonomous or assisted"); same for "Who runs the recovery curl"; name the API that issues
the `$OWE_TOKEN` bearer token the composed cURLs carry.

**Changes**
- **Node validity policy v1** (`owe/skills/journey_mapping/validity.py`): operational = ≥1 bound proof
  (code-verified event / linked warehouse source / live case source) **and** a composed verification curl.
  `Engine.approve_node` refuses a non-operational node; the Publisher blocks the journey; migration
  (`'validity' not in st`) resets approvals. UI: operational-definition block + chips, dashed gap nodes.
- **Case binding + vahan fixture**: `draft_from_handoff(bind=, events=)` binds handoff steps via
  `case.read` (case repos) then `git.read`; `build_vahan` fixture (`acko-rto-vahan`) with a passive
  `GET /vahan/cases/{order_id}/status`, an idempotent `POST …/redrive`, k8s ingress hosts on all 3
  branches, and a multi-runtime World where `_create_policy` publishes `policy.issued` (CDC-style).
- **Guardrail rubric v2** (owner decision, 8 Dec): the code-evidence floor is a *recommendation*, not a
  lock. Any tier may be picked; a looser choice records `guardrail.override` (floor, rubric rule, note)
  on the node and shows at approval; tightening clears it. The Publisher refuses a looser tier whose
  override is not recorded. Two refusals remain (sense, not access): autonomy / `ai_agent` with no
  composed recovery action. Evidence is never rewritten (`safe_to_repeat` stays honest).
- **Recovery automation v2** (`properties.py`): defaults unchanged (writes → human); the select is
  amenable — flipping to the AI agent is a recorded per-node override in the basis text.
- **Token route** (journey-mapping 2.4.0): the fixture declares `POST /vahan/auth/token`
  (`service/auth.py`, labeled synthetic); `_token_source` in `curls.py` names it in each curl note with
  pinned `file:line@sha` evidence; services without one keep the placeholder. The route's docstring
  names no `vahan.*` topic, so it can never be picked as a recovery action.

**Checked:** 95/95 tests; live at 127.0.0.1:8776 — 9 vahan states valid, tier flipped to Autonomous and
recovery to AI agent through the UI, override chip + honest "No idempotency guard" badge + token-documented
cURLs all visible. Journey stays `publishable: false` (fixture binding ≠ verified deployed repo; `matched=0`
is honest). **Not verified:** any live ACKO/Parivahan access (all fixture-labeled), real identity-provider
binding for the token, physical source lineage, refund bank-settlement proof.

**Git:** commits `9943f5c` (validity), `368da92` (rubric v2), `8642328` (amenable select), `0dd58c2`
(token route) on `ag_dev`; pushed `ag_dev → sr_dev` (fast-forward `9943f5c..0dd58c2`); local `sr_dev`
matches. `origin/ag_dev` (34c4829) and `origin/main`/`pt_dev` (87ef019) do not have this work.
Untracked: `AckoOWE-87ef019.zip` (never commit); `.owe/` stays gitignored.

## 2026-12-07: Console cleanup, Voice of Customer on Ask, Journey Manager rework

**Owner asks:** nav order Ask · Cases · Journeys (with history) · Atlas; one Journeybook (merged into Journeys);
Ask shows live top 10% customer problems by LoB, click to start a journey; clearer node configuration; enforce the
guardrail rubric (risky, refund, high-stake, customer-facing → human); smooth stage transitions.

**Changes**
- Nav: Journey Studio and Journeybook merged into **Journeys**. Left column = working draft + saved-version history.
- **Ask → Voice of Customer** (`owe/discovery/voc.py`, `GET /api/dx/voc?days=7|14[&day=YYYY-MM-DD][&refresh=1]`):
  aggregates from `cs_gold.datamart_tickets_summary_wisdom_poc_v2` (~200 MB, dry-run + 1 GB cap, no ticket text or
  customer fields). Noise reasons (IVR, call drop, undefined, non-ACKO) removed; top 10% of problem groups ranked.
  Each pain point carries a full journey-construction goal; "Map this journey" starts a case seeded with LoB, journey
  and volume (`intake.apply_voc`). Without gcloud, a labelled snapshot captured 7 Dec 2026 is shown.
  Boards persist per day in `.owe/discovery/voc.sqlite3`; the calendar opens saved boards and rank movement is shown.
- **Guardrail rubric** (`owe/guardrail_rubric.py`): per-node floor + rules; enforced in `Engine.edit_draft` and the
  Publisher; shown as locked tier options. `GET /api/guardrails`.
- **Node review**: one card per node (owner with Git suggestions, target with units, tier, decision); three review
  checks required before **Approve** (approve also saves). Save draft, Save journey, Approve journey and Publish stay
  separate buttons. Six-gate progress bar. Stage transition overlay between Ask → Discovery → Mapping → Manager → Publish.
- Rule-based claim journeys now enumerate registered → documents requested → under review → approved → settled.

**Checked:** 38 OWE tests pass (`tests.test_voc` added); browser run: VoC → case → discovery → mapping → node
approvals → save → approve journey, no console errors. **Not verified:** live BigQuery from the Mac (the app falls
back to the snapshot and says why), live Bifrost.

## 2026-12-06 (later still): Connections asks for email + key

**Decision (owner):** setup asks for the Bifrost **email and key only**. No password.
**Change:** Connections has an email field next to the key; both are required and the email must look valid.
Both are stored in `.owe/discovery/` (`bifrost.key`, `bifrost.email`, mode 600, gitignored). The email is sent as the
request `user` field. `OWE_BIFROST_EMAIL` and `OWE_BIFROST_API_KEY` still work as overrides.
**Checked:** against the repo's fake gateway: missing or bad email rejected, both files saved, email sent with chat requests.
**Not verified:** a live login with your key and email on the ACKO network.

## 2026-12-06 (later): "TLS: unable to get local issuer certificate" to the ACKO gateway

**Cause:** `owe/discovery/llm.py` `_tls()` trusted only Python's bundled certifi list. ACKO's gateway uses a
corporate root that macOS trusts but certifi does not. The OpenCode setup (`setup-mac.command`, shared in
Drive folder "Ackathon") avoids this by trusting `/etc/ssl/cert.pem` on macOS.

**Change:** `_tls()` now also trusts `/etc/ssl/cert.pem` on macOS and an optional `OWE_BIFROST_CA_FILE` PEM.
Verification stays on. Checked with a local self-signed HTTPS server: fails without the CA, passes with it.

**Not verified:** a live call to lpu-hack.ackodev.com from the Mac (needs the ACKO network/VPN).

## 2026-12-06: "Nothing works, UI stuck on Loading models…"

**Status:** Source Discovery runs end to end in the browser (headless Chrome) with no gateway key:
Ask OWE → case created → Brief captured (rule-based) → Discovery → Journey draft. 23 tests pass.
**Not verified:** live BigQuery, live Bifrost key, VPN access. The Mac run was not observed directly.

**Root causes found**
- The composer showed "Loading models…" forever when `/api/dx/models` failed. The loader swallowed
  the error and never retried.
- `api.handle()` only converted a few exception types to JSON. Any other error returned a non-JSON
  response, which hit the same silent path.
- `run-demo` did not stop an older server on the port. An old Python process with new static files
  can produce this mismatch (likely, not confirmed on the Mac).

**Changes**
- `owe/static/discovery.js`: a failed model load shows the error and a Retry button.
- `owe/discovery/api.py`: any unexpected error returns JSON (HTTP 500) and logs a traceback.
- `run-demo`: stops a previous `owe.server` on the same port before starting (other programs untouched).

**Decisions still open (owner)**
- Region-level metadata exception in the Source Discovery skill (see `owe/discovery/README.md`).
- Shared Atlas location (`OWE_ATLAS_DIR`).
- Journey Mapping draft covers only the bundled motor checkout; non-motor proofs stay on the case.

**Next**
- Restart with `./run-demo` (it now replaces the old server), then open http://127.0.0.1:8776.
- Add the Bifrost key under Status → Connections and run one live discovery on the ACKO network.

## 2026-12-08 evening (after 6 PM) — Vahan demo hardening

Rule for future changes: the product does not change. Add only what the Vahan case needs; never alter screens, gates or flows.

- **Rollback point:** the 6 PM zip = commit 36ced5d. Every later change is backed up in `.owe/rollback-174448/`.
- **Restore the Vahan journey:** stop the server, run `./restore-vahan-journey` (approved 9-node "RTO: Vahan Upload" from Journeybook), then run `./run-demo-live`. The running server overwrites state.json, so always stop it first.
- **BigQuery:** service account `wisdom-ai-poc@storm-wall-185017`, key `secrets/wisdom-ai-poc.json` (gitignored, 600). Sign-in confirmed on the Mac at 23:24.
- **GitHub:** your own credentials only. Order: `OWE_DISCOVERY_GITHUB_TOKEN`, then the `gh` login (bundled `gh` 2.106.1 in `.owe/tools/gh`; sign in once with `./gh-login`), then the git Keychain credential. Org `ackotech` (set by `run-demo-live`).
- **Bifrost:** generic gateway `https://lpu-hack.ackodev.com`; models from `/v1/models`.
- **Vahan rules (owner):** one row per issued car or bike policy (MotorAll1); attempts deduplicated by policy + `id`; `NO_QUALIFYING_VAHAN_RECORD` when there is none; `SCHEDULED` does not prove an upload ran; `SUCCESS` is confirmation. Feature: `domains/auto/vahan_attempts.*`, tool `warehouse.vahan_attempts` (journey-mapping grant).
- **Journey → Analyst:** on the Vahan journey, "Rebuild from BigQuery" calls the existing `rebuild_vahan` (36ced5d) to bind production evidence. "Continue to Analyst →" opens Upload recovery: Analyst (GBQ fresh FAILUREs ≤7 days) → Supervisor (cap 5) → approval + typed `RECOVER 5` → Doer → verify by later SUCCESS. No-repeat cache: `.owe/vahan_recovery/attempted.jsonl`.
- **Publishing a warehouse-evidence map:** stays blocked by the publisher until production Analyst intake and status checks are configured. That is by design; do not bypass it.
- **Open:** the `X-SOURCE-ID` value; confirm `id` is the attempt id with the table owner.
- **23:55 Doer status fallback:** the internal status API (`auto-policy-prod.internal.live.acko.com`) is unreachable from the Mac. The Doer now reads the pre-check and verification status from BigQuery (`acko_autopolicy_uploadstatus`, latest row per policy) when that API fails. The recovery call is unchanged: the README POST to `maverick-prod.live.acko.com/api/v1/post-policy/upload/iib`. Nav label is "Doer Agent · Vahan".
