# Session notes (compact, newest first)

Keep this file short. Append a new dated entry each time a conversation is compacted.
Facts only; mark unverified items as such. Never store keys, tokens or customer data here.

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
