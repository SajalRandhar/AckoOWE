# OWE Journey Resolution — platform guide

OWE makes sure every stalled customer reaches the promised outcome, and every decision explains itself.
It implements the HLD end to end: **design and publish → monitor and recover → fix and prove**, with humans
in the loop where judgement, money or customers are involved.

```
DESIGN AND PUBLISH   Source discovery → Journey Mapping Agent → Journey Manager (human) → Publisher
MONITOR AND RECOVER  Source events → State machine → Analyst → Supervision → Doer Agent | Human Specialist
                     └──────── verify fresh source evidence before advancing ────────┘
FIX AND PROVE        Code-Fix Agent (learns from Git, proves with tests) → Engineer (human) → Release → Analyst verifies
```

## Run it

```sh
./run-demo            # http://127.0.0.1:8776 — Python 3.10+ and git; no packages to install
./run-demo 8876       # another port
python3 -m unittest tests.test_owe_platform tests.test_owe_discovery -v
```

The console opens on **Ask OWE**. Layout: an icon rail grouped by the HLD lanes (Design · Monitor · Fix · Govern),
the **Casebook** history as a second column on Ask/Cases, and a chat-style main column with the composer docked.

### Ask OWE → Source Discovery (live)

Anyone types a problem in plain words. The **Brief** skill captures it, and **Source Discovery 2.0** starts on its
own: it searches BigQuery metadata, Segment events and code, reuses the **Source Atlas** first, and streams every
step (why, exact SQL, result, bytes, origin). **Send to Journey Mapping** hands the case to the Journey Mapping
Agent through `Engine.discover`. Cases without a matching deployed Git/runtime binding become inactive candidate
drafts: they can be saved in Journeybook but cannot be published. Details and configuration:
[`owe/discovery/README.md`](../owe/discovery/README.md). The only secret is a personal Bifrost key
(`OWE_BIFROST_API_KEY` in `.env`, or **Status → Connections**); BigQuery uses your `gcloud auth login`.

Local demo state lives in `.owe/studio/` (gitignored). Journeybook versions use the shared SQLite artifact
database there; the simulated world remains in `state.json`. **Settings → Reset demo** rebuilds everything.

### Five-minute demo script

0. **Ask OWE**: type a problem (or pick an example). Watch the Brief appear, then Source Discovery's live trace and
   summary; open any step for its SQL and cost; answer a question inline; then **Send to Journey Mapping**.
1. **Command Center** shows six hours of source events already flowing. Click **Discover the journey from code**.
2. **Journey Studio**: the Journey Mapping Agent parsed the service at the deployed commit. Note the red **code risk**
   (`on_upi_webhook()` reaches *Payment captured* and stops). Click states to see their evidence: emitting line, demo
   source, candidate production table, p50-based proposed state target and guardrail tier with its code rationale.
   Save each node, approve its configuration, save the journey to Journeybook, then approve the journey. A separate
   **Publish approved journey** action locks the version and starts demo monitoring.
3. Publishing replays history: customers already stuck appear at once. **Problems** lists them precisely:
   stuck step, segment with lift, root cause in code or business rule, premium waiting, customer voice.
4. **Recovery**: the Doer re-requests issuance for UPI customers (Autonomous tier, idempotent) and the runs advance
   only when the Policy DB proves `policy.issued`. PDF retries fail on the timeout bug, so after two attempts
   they escalate to Document Services. KYC and bounced-email cases go straight to people. Approve the
   **Assisted-tier customer update**.
5. **Code fixes**: two branches are ready. Each shows the commit that caused the regression (#412, #431), the minimal
   inverse patch, and a regression test cloned from the repo's own tests that **fails before and passes after**.
   **Approve & launch**: the branch merges, the running service switches to the new commit, escalated runs go back
   to the Doer, and the Analyst verifies the fix on the next customers in the segment. Problems turn **Resolved**.
6. **Decision ledger** / any **Why?**: reasoning, evidence, confidence, alternatives rejected, guardrails applied
   and every tool call — including denied ones.

## Architecture

| Layer | Where | Notes |
| --- | --- | --- |
| Skill runtime | `owe/skillkit.py` | Loads `SKILL.md` contracts, enforces tool grants, records decisions (ledger). |
| Skills (agents) | `owe/skills/<name>/` | `SKILL.md` + `agent.py` + `evals/cases.json`. One per HLD box. |
| Engine | `owe/engine.py` | State, gates and orchestration: state machine, SLA timers, freshness watermarks, persistence, human actions. |
| Source world | `owe/world.py`, `owe/fixture_repo.py` | Runs the **deployed commit** of a real Git repo for each customer. A fix changes behaviour only once merged and deployed. |
| Knowledge pack | `owe/context/sources.json` | What OWE knows about ACKO sources: tables, partitions, keys, status vocabularies, freshness, PII rules, states they prove. |
| SQL | `owe/sql/comms_proof.sql` | Partition-safe production queries for communication proof. |
| Connectors | `owe/connectors/sureos_mongo.py` | Read-only SureOS Mongo access with a cached context. |
| API + UI | `owe/server.py`, `owe/static/` | Standard library HTTP server; single-page console without a build step. |
| Ask OWE / Discovery | `owe/discovery/`, `owe/static/discovery.*` | Brief + Source Discovery 2.0, Casebook, Source Atlas; `/api/dx/*`. |
| Source Atlas | `atlas/` | One JSON per source + journeys + generated index; seeded from the knowledge pack; shareable via `OWE_ATLAS_DIR`. |
| Agent artifact store | `owe/storage/` | Versioned Journeybook records in SQLite for the local demo; PostgreSQL is the multi-user production target. |

### Skills

See the [skill workflow diagrams](OWE_SKILL_WORKFLOWS.md) for the nine skills in the demo.

| Skill | HLD box | Autonomy | Maintainers |
| --- | --- | --- | --- |
| [`brief`](OWE_SKILL_WORKFLOWS.md#brief) | Source discovery (intake) | read-only | Parth, Vijeta |
| [`source-discovery`](OWE_SKILL_WORKFLOWS.md#source-discovery) (2.0.0) | Source discovery | read-only | Vijeta, Parth |
| [`journey-mapping`](OWE_SKILL_WORKFLOWS.md#journey-mapping-agent) | Journey Mapping Agent | draft only | Sajal, Vijeta |
| [`publisher`](OWE_SKILL_WORKFLOWS.md#publisher) | Publisher | runs on human approval | Satya |
| [`analyst`](OWE_SKILL_WORKFLOWS.md#analyst-agent) | Analyst Agent | read-only | Parth, Prabhat |
| [`supervision`](OWE_SKILL_WORKFLOWS.md#supervision-agent) | Supervision Agent | assigns, notifies, escalates | Full team |
| [`doer`](OWE_SKILL_WORKFLOWS.md#doer-agent) | Doer Agent | Autonomous tier only | Full team |
| [`code-fix`](OWE_SKILL_WORKFLOWS.md#code-fix-agent) | Doer (engineering) | branch only | Full team (proposed) |
| [`release`](OWE_SKILL_WORKFLOWS.md#release-manager) | Launch the fix | runs on human approval | Full team (proposed) |

Adding a skill: create `owe/skills/<name>/SKILL.md` (frontmatter: name, version, title, role, autonomy, tools,
outputs, abstains_when, guardrails, maintainers), `agent.py` with `run(ctx)`, and `evals/cases.json`; register any
new tool in `Engine._register_tools`. `tests/test_owe_platform.py` fails if a skill lacks a contract, maintainers,
evals or implementation.

### Invariants enforced in code

* A run advances only on an event from the state's **system of record**. Action receipts, "marked done" and merged PRs never advance a run.
* **Freshness watermarks**: a run is overdue only once the proving source is complete past its deadline; until then it shows *evidence pending*.
* **Governance tiers** are approved by the Journey Manager and locked into the version: Autonomous (Doer acts) ·
  Assisted (Doer drafts, human signs off — e.g. customer messages) · Restricted (human only — refunds, KYC overrides, provider reconciliation).
* **Tool grants** come from `SKILL.md`; a call outside them raises `ToolDenied` and is logged.
* **Separation of duties**: the agent that writes a patch cannot merge or deploy it.
* **Idempotency**: every Doer action carries `run:action:attempt`; reuse is refused.
* A problem is **resolved** only when every affected customer advanced on proof and, for code defects, the fix is verified on a post-deploy cohort.
* **Journeybook** holds saved draft, approved and published journey snapshots. Node saves and approvals have separate
  status and content digests. Editing a node invalidates its approval and the current journey approval. A published
  journey remains active while a new draft is reviewed.

## Production sources (discovered 5 Dec 2026)

Metadata and aggregate-only queries; no customer rows were read. Full detail in `owe/context/sources.json`.

| Journey state | Production proof | Notes |
| --- | --- | --- |
| payment.initiated / captured / failed | `payinservice_silver.payment_flat` (status, webhook_status), `audit_log_flat` (PaymentAttempted) | Juspay dominates; auto UPI create→paid p50 20 s. |
| hand-off to issuance | `audit_log_flat` PaymentCallbackSent (lob) | Candidate; callback logging covers only part of traffic — verify. |
| policy.issued | `Stage.ackore_policy` (issued_on, policy_number) | Lineage to silver replica unresolved. |
| document.sent | `mongo_sureos_silver.communication_history` (SENT…) | Latest status per message; lag ~1–6 h. |
| document.delivered / bounced / opened | `stream_ingestion_prod_silver.acko_central_tpd_communication_history` (Delivery/Bounce/Open) | Event log; lag p50 ~3.6 days; filter `lob='auto' AND journey='policy'`. |
| refund settled | `payinservice_silver.refund.arn` | A refund without an ARN is initiated, not settled. |
| Claims stages | `firefly_silver.claim_stages` | ~36 stage codes; canonical path and loops recorded. |
| Claim payouts | `firefly_payment_manager_silver.firefly_ps_payment_flat` | `utr` = settlement proof. |
| Health / Life / Travel | SureOS Mongo (most trusted) | `python3 -m owe.connectors.sureos_mongo explore` on VPN with `OWE_SUREOS_MONGO_URI` set (read-only user). |

**Query rules:** dataset-scoped metadata only (`__TABLES__`, `<dataset>.INFORMATION_SCHEMA`); lower-bound the partition
column at the event window start; narrow columns, never free text or PII; dry-run and cap bytes billed. Gaps the
Source Discovery skill reports today: no production proof bound yet for *checkout started*, *issuance blocked* and
*PDF generated*.

## From demo to production

1. **Events in**: replace `World` with source adapters that turn `owe/sql/*.sql` results (and SureOS change streams)
   into events with `(order_id, name, t, source, table)`. The state machine, watermarks and agents are unchanged.
2. **Code**: point `Engine.repo` at a read-only clone of the owning service; keep `code-fix` on branches and open a GitHub PR instead of a local merge.
3. **Doer actions**: register real idempotent commands as tools (e.g. re-publish issuance request) with the same
   guard checks; keep refunds and customer messages out of the Autonomous tier.
4. **Pilot** per the PM plan: small real policies intentionally paused at failure states (failed payment, incomplete KYC) to prove live capture and resolution.

## Decisions folded in from the PM meeting (5 Dec 2026)

* Swarm roles map one-to-one to skills; Journey Manager approval is maker-checker and locks playbook tiers.
* Three governance tiers (Autonomous / Assisted / Restricted) with the examples from the blueprint.
* Supervision is the orchestrator and re-intervenes until the case reaches a terminal state.
* Skill-first development with evals per skill; read-only connectors; payment journey as the pilot.
