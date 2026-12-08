# Analyst monitoring and Supervisor intake

From the repository root, use Python 3.10+ to assess a batch of eligible S1 instances. The Analyst reads the approved Mapper export, calls its Node status adapters, and commits each assessment, next check, and current Supervisor handoff in one SQLite transaction. The recovery bindings travel separately from the Mapper to the Supervisor and Doer.

## Try three synthetic instances

```sh
examples=analyst_agent/monitor/examples
db=/tmp/owe-analyst-example-v3.sqlite
python3 -m analyst_agent.monitor assess --db "$db" --config "$examples/policy.json" \
  --cases "$examples/cases.json" --fixtures "$examples/observations.json" --at 2026-12-01T12:10:00Z
python3 -m analyst_agent.monitor inbox --db "$db"
```

At 12:10 UTC the issuance checkpoint has a seven-minute SLA. Capture has a 100-second target. The fixture keeps all three captures pending.

| Time since start | Projected issuance | Checkpoint deadline | Latest assessment | Next escalation check |
| --- | --- | --- | --- | --- |
| 115 s | 12:15:00 | 12:15:05 | On Track | 12:14:05 |
| 150 s | 12:15:00 | 12:14:30 | SLA Breach Risk | 12:13:30 |
| 450 s | 12:15:00 | 12:09:30 | SLA Breached | 12:12:00 |

All three captures have passed their individual target. Only the last two cases enter the Supervisor inbox, both with `node_id=issued`.

## Mapper → Analyst

[Example approved export](examples/policy.json). Journey Studio or a trusted publisher supplies this JSON after human review. The checked-in motor and health draft maps still need approved owners, timers, and verified bindings before they can produce a live export. Access to the export and bindings is controlled by the operator.

- `journey_name`, immutable `version`, `activate`, and `approval` identify the published decision. Supply a reviewer and a timestamp with timezone. A run keeps its S1 timestamp and version across checks. Use a new version for policy edits.
- `node_info` defines each destination node, its preceding milestone, and a Node API identifier, in path order. S1 comes from intake. An escalation rule spans two milestones. The customer rule always spans S1 to the goal. Each status adapter identifies inapplicable branches from source evidence.
- Each rule has `p50_s` from the Mapper or an explicit `approved_sla_s` from the reviewer. The approved override takes precedence. A positive P50 can serve as the SLA when the reviewer approves the version as supplied. A missing or zero P50 needs a positive override. The Analyst consumes these values.
- The Analyst forecasts each open escalation checkpoint from the last verified milestone on its path. The baseline is the Mapper’s historical median from that milestone to the checkpoint (`p50_s` for the whole span or optional `remaining_p50_s` by milestone). Older policies can use the sum of remaining transition P50s as an approximation. Elapsed time beyond the current transition P50 extends the projection. When available, `pending_after_p50_s` supplies the observed median total transition duration among completed transitions slower than their P50.
- A projected completion strictly later than the approved checkpoint deadline is **SLA Breach Risk**. A pending checkpoint at or past its deadline is **SLA Breached**. A projection on or before the deadline is **On Track**. Missing timing history on an active span is recorded as `forecast_unavailable`; the next check stays scheduled. Fresh state evidence can establish a breach even without timing history. These estimates describe durations among observed completions and carry no calibrated probability.
- Each span nominates its approved `risk_window_s` boundary for a forecast check, its deadline, or its `next_deadline_s` recheck after breach. The earliest span wins. Entering the warning window alone creates no work. Individual step clocks supply diagnostic context. The customer clock records late fulfilment.
- Publish at least one escalation span. If evidence has yet to establish an anchor, the Analyst uses the first applicable span’s cadence. After the last reached escalation, it follows the case at that span’s cadence until the goal is verified. Older exports may still contain intermediate `next_deadline_s` and `probe_retry_s` values, which do not drive the scheduler.
- `owner` is one of `Doer Agent`, `Doer + Human Ticket`, or `Human Ticket`. The Supervisor receives the owner for each applicable rule. Its assignment policy still governs actual actions.

## Status adapter and scheduled checks

Supply S1 instances as an array of `case_ref` (a stable salted pseudonym for this journey instance) and `started_at` with timezone. For live reads, replace `--fixtures` with `--bindings /path/to/status-bindings.json` and omit `--at`. Each Node API ID resolves through an operator-controlled binding of this form:

```json
{"capture_status":{"url":"https://adapter.example.invalid/capture/status","method":"GET","side_effect_free_verified":true,"token_env":"CAPTURE_STATUS_TOKEN"}}
```

Provide one binding per Node API in the approved export. The adapter receives `?case_ref=...` and returns `case_ref`, `node_id`, `observed_at`, `state` (`pending`, `reached`, or `not_applicable`), and the original `reached_at` for a reached milestone. The adapter owns the source-specific lookup and branch logic. Register only status reads whose side effects have been checked. HTTPS redirects are disabled. The optional bearer token comes from the named environment variable.

### Discover cases through the Mapper start-node API

For API-driven intake the approved Mapper export supplies `start_node_api` (for example `"start_node_api": "list_initiations"`). Bind this identifier to a verified read-only HTTPS GET using the same binding format as the state probes. The adapter must list eligible S1 instances for the requested `journey_name`, `version` and `node_id`. The first request omits the cursor. Subsequent requests include the last processed cursor.

Example adapter response (synthetic):

```json
{"journey_name":"example_issuance","version":"v1","node_id":"initiated","cases":[{"case_ref":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","started_at":"2026-12-01T12:00:00Z"}],"next_cursor":"event-101"}
```

Return an advancing opaque cursor on each nonempty page. An empty page may return a null cursor to retain the current position. The worker polls one page per cycle, saves its cursor in SQLite after processing the page, and deduplicates repeated starts by journey and case reference. Every initial assessment and scheduled recheck calls the status APIs referenced by `node_info[].node_api`, checking the goal first. The start listing supplies the S1 identity and occurrence time.

Run the worker once per approved journey version with its config and bindings:

```sh
python3 -m analyst_agent.monitor watch --db "$db" --config "$approved_export" --bindings "$status_bindings"
```

### Start proactive monitoring

For file-based intake, supply the running worker with a persistent SQLite path and an intake JSON file containing eligible S1 instances. The worker assesses new cases automatically, including ones subsequently added to that file. Update the file by atomic replacement. Alternatively, omit `--cases` if an S1 intake process already enrolls cases via `assess`.

```sh
python3 -m analyst_agent.monitor watch --db "$db" --config "$approved_export" \
  --bindings "$status_bindings" --cases "$s1_intake"
```

Run this foreground command under the deployment's process manager for continuous availability. It uses the current UTC time, wakes at the earliest scheduled escalation, and checks for newly enrolled cases at least every `--poll-seconds` while idle (default 5). After restart it processes overdue cases from the same database. Cases with a verified final node have no next check. A one-shot `recheck` command is also available for operators.

The scheduler reads the latest committed generation from `history` for each case and pinned version. Each probe cycle appends one assessment with its actual `checked_at`, classification (when evidence supports one), and next escalation check. Evidence gaps preserve the last verified milestones and follow the escalation schedule. The worker reassesses open cases with legacy timers once to establish the new schedule. Earlier history remains available. For a case’s timeline, use a bound case reference and journey name:

```sql
SELECT generation, checked_at, classification, node_id, escalation_node_id, next_check_at
FROM assessment_history
WHERE journey = :journey AND case_ref = :case_ref
ORDER BY generation;
```

Store the live database outside the checkout. Fixture and live runs use separate databases.

## Analyst → Supervisor

The Supervisor reads `python3 -m analyst_agent.monitor inbox --db "$db"` as **JSON Lines**, one current actionable case per line. The schema is `analyst.monitor.v1`. Each packet includes the stable `case_id`, `revision`, environment mode, journey/version, reviewer, case pseudonym, classification, source observations, original timestamps, applicable rules with SLA/owner/due time, and `next_check_at`. The top-level `escalation_node_id` and its compatibility alias `node_id` identify the destination of `trigger_rule_id`. The `progress_node_id` is the latest proven step on that span. The Supervisor uses it and the current authoritative state to select the granular recovery node, then looks up that node’s inputs in the case’s published journey version. A change of granular progress creates a new actionable revision on the same case. Both the trigger and the next check identify escalation checkpoints. When spans overlap they can identify different checkpoints. The first deadline is the highest severity and then earliest due. Its `forecast` records the milestone, historical basis, and projected finish. The packet carries `assessment_policy=escalation_forecast.v1`. Older open assessments are rechecked once against their pinned Mapper policy before they can enter the inbox again.

Persist the Supervisor task with `case_id` as its key and apply each revision idempotently. Then acknowledge that revision:

```sh
python3 -m analyst_agent.monitor ack --db "$db" --case-id "$case_id" --revision "$revision"
```

A changed actionable deadline or severity publishes an updated revision. Duplicate reads and worker retries keep the same case ID. An acknowledged revision stays out of the inbox. New evidence of progress, completion, or an evidence gap withdraws outstanding work from the inbox. Before acting on a previously accepted case, the Supervisor can read its latest state from `runs.latest` by `case_id`. `history` retains the assessments, including earlier breaches. The Supervisor owns assignment and recovery.

The existing retrospective `case_findings.json` format and validator continue to serve replay runs. The monitoring inbox adds an input path for approved operational SLAs, where a missed step and a breached customer promise have distinct meanings.

### Journey Studio publication

Discover a service journey, review its nodes, then save, approve, and publish it.
The local motor simulator proposes a monitor for the unique path from start to
customer success. It measures elapsed P50 across each escalation span directly
from the synthetic cases. Alternate closed outcomes such as payment failure stop
the clock without counting as fulfilment. Exception states can still recover.
A candidate Casebook draft retains its existing publication gates.

In Journey Manager, review **Analyst monitoring** before approval. Node targets
apply to the transition leaving the Studio state. The arriving node supplies
the status adapter and recovery owner. The fixture proposal uses a risk window
of one fifth of the target and a 60-second evidence freshness limit. A terminal
escalation with no retry target uses its measured span SLA. Reviewers can edit
these proposed values. Changing a timing, routing or escalation field on a node
regenerates the default fixture proposal. A customized policy keeps its values
and requires a fresh review after these edits. Where no unique success path or
measured escalation policy is available, configure the monitored path explicitly.

The save API accepts an optional `analyst_monitor` object with the fields shown in
the review panel. Saving a change invalidates journey approval. Publication adds
the reviewer, approval time, Mapper source revision, stable journey ID and
version to produce [the published policy schema](published-policy.schema.json). Get the current policy from
`GET /api/journey/analyst-policy` or pin a specific version with `?version=v1`.
Older publications without a policy return HTTP 404. Saving this JSON directly
provides the worker's `--config`. Recovery cURLs stay in the published version's
node index for Supervisor lookup. API identifiers in the policy refer to status
adapters; a candidate cURL is never an executable binding.

The running simulator drives intake and due checks against its authoritative
synthetic service events. With the default demo state directory, inspect the
worker's database and pending Supervisor handoffs with:

```sh
sqlite3 .owe/studio/analyst_cases.sqlite3 'SELECT classification, count(*) FROM assessment_history GROUP BY classification'
python3 -m analyst_agent.monitor inbox --db .owe/studio/analyst_cases.sqlite3
```

Existing cases finish under their original policy version. New cases enter the
active version. Studio's synthetic policy is fixture-only. Operational monitoring
uses the existing `watch --bindings` entry point with an approved live policy,
registered passive start/status adapters, and a separate database.
