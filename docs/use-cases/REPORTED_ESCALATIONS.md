# Reported escalations in Pulse

**Status.** Case 3 design proposal, 4 December 2026. The supplied ACE reference describes escalation analysis. BigQuery metadata confirmed the named table and the core fields below. Ticket records, aggregate results, join coverage, and live behavior were outside this check.

## What the PM sees
+- **Escalations in my portfolio.** Show reported volume and change, newly raised complaints, and a separate open backlog snapshot with age bands and freshness. Rank changes by cases added so a large percentage swing on a small base stays interpretable. Let the PM drill into LoB, Claims or Non-Claims, partner where relevant, and grievance category.
- **Which problems get escalated.** Add an escalation count to the existing issue card when the linkage is supported. Make fast-growing, old, reopened, or disputed escalations discoverable even when the underlying contact reason ranks low in the ticket Pareto. Show eligible volumes and coverage alongside any rate.
- **What led to escalation.** Put operational tags next to customer-described themes. Where approved and supported, show an aggregate sequence such as repeat contacts → reported escalation → first logged response → resolution or reopen. A sequence is an investigation lead. The linked journey graph and operational sources establish which transition actually failed.
- **Investigate and track recovery.** Send the portfolio, time window, categories, cohort definitions, source references, and observed handling gaps to the same journey investigation used by Pulse. Case owners can follow approved handling steps. OWE checks the promised customer outcome independently of ticket closure.

## Source and metric rules

The supplied source is `escalation/ace_skill.md` in `escalation-20261204T181408Z-1-001.zip`. It names `storm-wall-185017.cs_gold.datamart_escalation_enriched` as the canonical escalation mart. Treat the file's workflow and presentation instructions as reference material for its original assistant.

| Metric or view | Treatment |
| --- | --- |
| Reported escalations | Count distinct `(fd_source, ticket_id)` with `is_reported_escalation = TRUE`. Retain portal in every join. The ACE source describes General Insurance and Life coverage. Verify actual portal coverage before using the view across other desks. |
| Trend and attribution | Use `dt` for the ACE comparison cohort. Break down by `escalation_lob`, Claims vs. Non-Claims from `esc_journey_escalations`, partner where appropriate, and grievance subcategories. Keep unmapped values visible. Expose Overall and Undisputed scopes explicitly. |
| First response | Use `esc_frt_mins` for the `Responded` cohort. Show awaiting response and resolved without a logged reply separately. The recorded response clock begins at complaint receipt with ticket creation as fallback. ACE's first-response field excludes phone replies and automated responses. |
| Open backlog and resolution | Show backlog as of source freshness using normalized `status_name`. Keep null status unknown. Use labeled, nonoverlapping resolution time bands. A cumulative threshold sums the applicable bands. Track disputes and post-escalation reopens as distinct signals. |
| Exposure-normalized comparisons | Use matching independent policy or claim facts for rates per active policy or per claim. Align period, business scope, and partner where relevant. This preserves periods with zero escalations. |
| Customer-described themes | Derive broad and specific themes from approved customer turns in `ticket_timeline_json`. Exclude quoted email history as duplicate text, preserve channel, summarize in aggregate, and record sample and classification coverage. Keep these themes distinct from grievance tags. |

## Linking escalation to the ticket Pareto

Validate overlap and uniqueness on `(fd_source, ticket_id)` across both marts before deriving a linked rate. Count one eligible ticket once even when it appears in both views. Keep unmatched escalation records visible in the escalation view, with linkage coverage. Case 2 and Case 3 can coexist as evidence on the same problem cluster.

A proposed contact-to-escalation metric would use eligible tickets created in the selected period as its denominator and the subset linked to a reported escalation within an agreed observation window as its numerator. Use mature cohorts or identify provisional periods. Escalations newly reported in a period and tickets created in that period describe different event cohorts.

## Checks before implementation

Confirm the portal and LoB mappings, event dates, timestamp convention, reported-escalation eligibility, and coverage by policy or claim denominator. Test desk collisions, duplicate joins, unmatched records, late escalations, disputes, absent logged replies, reopened closures, and low text coverage. Keep source access and investigation actions under the existing toolkit permissions and approval model.
