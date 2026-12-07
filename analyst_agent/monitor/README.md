# Analyst monitoring and Supervisor intake

From the repository root, use Python 3.10+ to assess a batch of eligible S1 instances. The Analyst reads the approved Mapper export, calls its Node status adapters, and commits each assessment, next check, and current Supervisor handoff in one SQLite transaction. The recovery bindings travel separately from the Mapper to the Supervisor and Doer.

## Try three synthetic instances

```sh
examples=analyst_agent/monitor/examples
db=/tmp/owe-analyst-example.sqlite
python3 -m analyst_agent.monitor assess --db "$db" --config "$examples/policy.json" \
  --cases "$examples/cases.json" --fixtures "$examples/observations.json" --at 2026-12-01T12:10:00Z
python3 -m analyst_agent.monitor inbox --db "$db"
```

The first case has 60 seconds left before its capture deadline. Its next check is the risk boundary at 12:10:30 UTC. The second has exactly 30 seconds left and enters the risk window. The third has exceeded the deadline and will be checked again at 12:10:45. The inbox contains the second and third cases. The example numbers and reviewer are synthetic.

## Mapper → Analyst

[Example approved export](examples/policy.json). Journey Studio or a trusted publisher supplies this JSON after human review. The checked-in motor and health draft maps still need approved owners, timers, and verified bindings before they can produce a live export. Access to the export and bindings is controlled by the operator.

- `journey_name`, immutable `version`, `activate`, and `approval` identify the published decision. Supply a reviewer and a timestamp with timezone. A run keeps its S1 timestamp and version across checks. Use a new version for policy edits.
- `node_info` defines each destination node, its preceding milestone, and a Node API identifier, in path order. S1 comes from intake. An escalation rule spans two milestones. The customer rule always spans S1 to the goal. Each status adapter identifies inapplicable branches from source evidence.
- Each rule has `p50_s` from the Mapper or an explicit `approved_sla_s` from the reviewer. The approved override takes precedence. A positive P50 can serve as the SLA when the reviewer approves the version as supplied. A missing or zero P50 needs a positive override. The Analyst consumes these values.
- `risk_window_s` is the reviewer’s lead time before a deadline. At the risk boundary an open rule becomes **SLA Breach Risk**. At the deadline it becomes **SLA Breached** if the milestone is still pending. A milestone reached exactly at its deadline is on time. Earlier open rules are **On Track**. Across rules, breach takes precedence over risk. Each rule retains its scope and owner.
- `next_deadline_s` sets the approved interval to recheck an already breached rule. The timer takes the earliest future risk boundary, deadline, or breached-rule recheck across all applicable rules. Revisiting a case never changes the original deadline.
- `owner` is one of `Doer Agent`, `Doer + Human Ticket`, or `Human Ticket`. The Supervisor receives the owner for each applicable rule. Its assignment policy still governs actual actions.

## Status adapter and scheduled checks

Supply S1 instances as an array of `case_ref` (a stable salted pseudonym for this journey instance) and `started_at` with timezone. For live reads, replace `--fixtures` with `--bindings /path/to/status-bindings.json` and omit `--at`. Each Node API ID resolves through an operator-controlled binding of this form:

```json
{"capture_status":{"url":"https://adapter.example.invalid/capture/status","method":"GET","side_effect_free_verified":true,"token_env":"CAPTURE_STATUS_TOKEN"}}
```

Provide one binding per Node API in the approved export. The adapter receives `?case_ref=...` and returns `case_ref`, `node_id`, `observed_at`, `state` (`pending`, `reached`, or `not_applicable`), and the original `reached_at` for a reached milestone. The adapter owns the source-specific lookup and branch logic. Register only status reads whose side effects have been checked. HTTPS redirects are disabled. The optional bearer token comes from the named environment variable.

Invoke the following command periodically for each active or still-pinned version. A restarted worker picks up due instances from the same database. New S1 instances enter through `assess`.

```sh
python3 -m analyst_agent.monitor recheck --db "$db" --config "$approved_export" --bindings "$status_bindings"
```

Missing, stale, contradictory, or uncorrelated evidence records an evidence gap and schedules `probe_retry_s`. The prior consistent milestones are preserved. A verified goal ends the timer and records any observed late completion using source occurrence time. The goal can close a run even if an intermediate milestone is missing. Store the live database outside the checkout. Fixture and live runs use separate databases.

## Analyst → Supervisor

The Supervisor reads `python3 -m analyst_agent.monitor inbox --db "$db"` as **JSON Lines**, one current actionable case per line. The schema is `analyst.monitor.v1`. Each packet includes the stable `case_id`, `revision`, environment mode, journey/version, reviewer, case pseudonym, classification, source observations, original timestamps, applicable rules with SLA/owner/due time, and `next_check_at`. The first rule is the highest severity, then earliest due. `kind` distinguishes node, escalation, and customer clocks.

Persist the Supervisor task with `case_id` as its key and apply each revision idempotently. Then acknowledge that revision:

```sh
python3 -m analyst_agent.monitor ack --db "$db" --case-id "$case_id" --revision "$revision"
```

A changed actionable deadline or severity publishes an updated revision. Duplicate reads and worker retries keep the same case ID. An acknowledged revision stays out of the inbox. New evidence of progress, completion, or an evidence gap withdraws outstanding work from the inbox. Before acting on a previously accepted case, the Supervisor can read its latest state from `runs.latest` by `case_id`. `history` retains the assessments, including earlier breaches. The Supervisor owns assignment and recovery.

The existing retrospective `case_findings.json` format and validator continue to serve replay runs. The monitoring inbox adds an input path for approved operational SLAs, where a missed step and a breached customer promise have distinct meanings.
