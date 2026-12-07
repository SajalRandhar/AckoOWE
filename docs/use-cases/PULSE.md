# Pulse product concept

**Status.** Proposed PM experience, 4 December 2026. Pulse is a working name. The initial data sources are the three User Obsession marts. The same experience should work across lines of business with sufficient source coverage.

## How problems become visible

| Case | Evidence available to Pulse |
| --- | --- |
| 1. Unreported problem | No evidence today. Keep this as a visibility gap. Operational discovery may later establish evidence independently of support contacts. |
| 2. Ticket exists | Support tickets show recorded demand, contact reasons, and follow-ups. Calls and VoC can add context where covered. |
| 3. Ticket was escalated | A reported escalation adds grievance evidence and handling history. Show it on the linked problem cluster and in a dedicated [reported escalations view](REPORTED_ESCALATIONS.md). Count the ticket once in the ticket Pareto. |
| 4. Public footprint | Reserved for a later review once the user supplies the social evidence and source context. |

## What the PM sees

1. **My portfolio.** Open on the PM's authorized lines of business and the last complete reporting period. Show customer tickets, repeat rate with coverage, and the largest change in contact reasons versus a comparable prior period. Show freshness by source. Provide a way to switch portfolio, line of business, journey, channel, and period.
2. **What customers contacted us about.** A ranked Pareto shows ticket volume by line of business → journey → reason → subtype. Bars show counts and share. The cumulative line shows how many leading reasons make up a given share of that selection. A companion view shows the reasons driving the largest increase in volume so an emerging issue can surface even when it has a low absolute count. Keep unknown classifications visible.
3. **What keeps bringing people back.** Click a reason to see repeat rate and eligible population, top follow-up reasons, resolution-time tail, and channel mix. The prior-reason → follow-up-reason view should distinguish customers asking about the same issue from customers contacting ACKO about a different next step. Use call evidence and approved VoC themes to show where the structured labels lump together distinct experiences. Keep labels, customer symptoms, and root-cause hypotheses distinct.
4. **Start Trace.** Hand the selected problem or subgroup and its saved evidence scope to Trace. Use Trace for the journey, evidence, setup, and ownership draft. Pulse links back to the Home intake when the problem is outside the snapshot.

**Illustrative walkthrough.** A Motor PM opens a cluster for policy documents after payment. The follow-up panel suggests three possible paths: a policy was never issued, it was issued but inaccessible, or the customer could not find the link. Pulse starts an investigation with those hypotheses and the observed cohort. The resulting graph links payment, issuance, document service, and the customer-facing screen. If the evidence confirms that document access is the blocked transition, OWE drafts a monitor for that transition with the document service as the proposed evidence source. These examples illustrate behavior and do not describe measured ACKO issues.

The [evidence drill-down proposal](PULSE_EVIDENCE.md) gives PMs a way to review subclusters and source coverage before deciding whether to trace an issue or draft a customer outcome to track.

The local [portfolio catalog](../../domains/support/portfolios.demo.json) shows which LoBs have synthetic data and which are awaiting an approved source. **All connected** includes only the former. **Update Pulse** runs the versioned background classifier and publishes a replacement snapshot after successful validation. The model assigns synthetic support examples to approved paths. Counts, links, and escalation coverage are calculated from source records.

**[USER DECISION]** The future live refresh will run reviewed, parameterized SQL for the selected portfolio and reporting period. The job will pass approved, de-identified text to the employee's default provider and model using that employee's saved key and a versioned template. Warehouse execution uses the configured BigQuery identity. OWE validates the structured output and combines it with source counts to produce the saved Pulse view. Capture the provider, model, SQL and template versions when refresh starts. Opening Pulse serves the last published snapshot. A failed refresh leaves that snapshot available.

## Source roles and metric contract

BigQuery metadata was checked for all three `storm-wall-185017.cs_gold` tables on 4 December 2026. The four User Obsession exports contribute 40 synonym entries, 82 metric definitions, 83 reviewed query templates, and 73 knowledge rules. They contain definitions and SQL examples rather than a current Pareto result. Some reviewed queries return row-level records and are unsuitable as saved Pulse queries. Treat source notes and SQL as reference material.

| Source | Proposed role | Rules that change the result |
| --- | --- | --- |
| `datamart_tickets_summary_wisdom_poc_v2` | Default volume and reason Pareto, repeats, effort, resolution | Include `mail_exclusion_flag = 'Included'` and `parent_ticket_id IS NULL`. Count distinct `(fd_source, ticket_id)` by `created_at` on the Indian reporting clock. Start with `lob`, `journey`, `fd_type`, `fd_sub_type1`, and `fd_sub_type2`. Include all eligible fresh, repeat, and unjudgeable tickets in volume. Calculate repeat rate among Fresh and Repeat only, with coverage shown. |
| `datamart_calls_summary_wisdom_poc_v1` | Separate calls view, evidence for reason mix, and answered calls without a linked ticket | Source rows are call steps. Count inbound calls once by `call_id` after applying eligible service filters. Choose and version a call-level reason policy before producing a call Pareto. The supplied disposition metric counts answered steps. The supplied context reports Life calls are outside this mart's coverage. |
| `datamart_voc_summary_wisdom_poc_v2` | Enrich structured reasons with approved, de-identified aggregate themes | Schema has `ticket_id` and `ticket_timeline_json_masked`, without desk. Restrict linkage to provably unambiguous ticket IDs or obtain a desk-qualified source. Treat timeline text as sensitive and skip raw text in the PM screen and repo. Show coverage gaps where classifications or text are unavailable. |

### Counting and classification

- For the volume Pareto, each eligible ticket belongs to one primary bucket at the selected taxonomy level. Divide each bucket by all eligible tickets in the selection, including Unknown. Show multi-label themes in a separate view with their own denominator and coverage so overlapping themes cannot inflate the Pareto.
- Call and ticket counts are distinct measures. A call can generate a ticket, and an answered call can have no linked ticket. Keep separate totals. The reviewed linkage metric uses an existence check on trimmed `call_id` or `ucid` to avoid expanding the call count. Validate one-to-many associations before using the same keys to attribute reasons across channels.
- Start with the existing reason taxonomy and preserve source labels. Review classification changes and version category mappings so a taxonomy change cannot masquerade as a demand shift. Retain provenance for approved VoC themes and treat low coverage as a limitation.
- Averages and headline percentages should carry their eligible denominators. Separate volume, growth, repeat contact, and approved high-impact signals so frequent questions and lower-volume problems can both attract attention.

## What needs validation before live numbers

1. Reconcile the approved LoB, journey, category, and subtype mappings across desks and channels, including how unknown values and multi-reason cases are handled. Confirm the source of the latest complete date for each mart.
2. Validate metadata against the exported SQL before adopting it. The `Customer Tickets` expression references `ticket_key`, which is absent from the current ticket schema. The reviewed queries construct a desk-qualified key from the two present fields. The field-completeness template also references `agent_hashed`, absent from the current calls schema. These templates need compatibility checks before execution.
3. Confirm source grains, snapshot dates, coverage, reason completeness, and join cardinality using bounded aggregate checks. Reconcile the sum of buckets to eligible ticket totals for the same filters. Keep a visible unknown bucket. Measure VoC linkage and theme coverage independently per desk.
4. Confirm sharing boundaries for each PM portfolio and approved aggregation rules for the VoC pipeline. Store versioned metric definitions, mappings, source references, and evaluation fixtures in the platform's curated memory. Keep active investigation and monitor state in the durable workflow store.

## Proposed delivery sequence

| Slice | What it proves |
| --- | --- |
| Ticket Pareto and reason drill-down | A PM can prioritize demand in their portfolio and reconcile the chart to the governed ticket count. |
| Repeat paths, call linkage, and VoC themes | A PM can distinguish volume from repeat friction and see how much of each source the insight covers. |
| Journey investigation and monitoring | A selected cluster makes a reproducible investigation, points to a versioned graph, and can lead to a reviewed monitor with actionable evidence. |

**Source references.** User Obsession exports supplied 4 December 2026: `knowledge` rules on ticket populations, repeats, call grain, linkage and VoC coverage, `metrics` definitions for Customer Tickets, Repeat Queries %, Repeat-Evaluable Coverage %, and Call Disposition Mix, `reviewed-queries` examples for Repeat-of-What Matrix, field completeness and calls without a ticket, and `synonyms` entries for contact reason, ticket and channel terminology.
