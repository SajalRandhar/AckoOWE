# Pulse subclusters and evidence

**Status.** Local synthetic implementation for product review, 5 December 2026. Live counts and causes need evidence from linked sources.

## The problem detail

Selecting **Policy documents missing** in the Pareto opens its L1 detail. The panel carries through the saved portfolio snapshot, then shows ticket count, change, and linked reported escalations. Subclusters are ranked by volume. Keep **Unclassified** visible and show how many tickets link to operational evidence for the selected level. Repeat share and alternate subcluster rankings remain future additions.

| Level | Purpose | Example |
| --- | --- | --- |
| L0 | Line of business | Motor |
| L1 | Why the customer contacted ACKO | Policy documents missing |
| L2 | A recurring experience in the customer's words | “The document never arrived”, “The link won’t open”, “I can’t find my policy” |
| L3 | A more specific variant supported by evidence | Under “The link won’t open”: expired link, signed-in download error, or failure type unknown |

LoB and journey supply context. L2 and L3 names can be suggested from approved tags or de-identified customer accounts, with human review of material category changes. Keep the original source labels in the evidence drawer. A customer account can establish what they experienced. A technical classification such as **expired link** requires supporting evidence. RCA stays provisional until a cause is established independently.

## Evidence beside each group

| Illustrative L2 group | Evidence to inspect | What can change the investigation |
| --- | --- | --- |
| The document never arrived | Verified payment state, policy ledger, document creation record, and delivery receipt | A known capture with an authoritative issuance check still pending points to a different transition from a generated document with no delivery confirmation. |
| The link won’t open | Correlated document request, response status, authorization context, and a redacted error category | A verified expired-link response routes differently from a permission failure. A missing trace leaves the reason unknown. |
| I can’t find my policy | Issuance proof, successful access check where available, and relevant account navigation or VoC evidence | An accessible document and recurring navigation difficulty justify testing discoverability. Availability alone does not establish that the customer found it. |

Each evidence item shows what it supports, source and freshness, matching coverage, and contradictions or missing checks. Use distinct states for **Customer reported**, **Corroborated**, **Conflicting evidence**, and **Unknown**. Show repeat and escalation as overlays on the volume count. Use one primary bucket per ticket per taxonomy level for rankings. Additional themes may overlap and need a distinct view and denominator.

The local fixture links three synthetic tickets to operational journey samples. All subgroup totals and coverage come from the saved snapshot. **Start Trace** carries the selected subgroup and snapshot into Trace, where ownership drafts are managed. Only **Update Pulse** requests a new snapshot for the selected portfolio.

## Actions after the evidence review

1. **Trace this issue** opens the journey graph at the selected stage, or starts a scoped discovery draft with the subgroup and its evidence. Use this when the problem still needs an explanation.
2. **Own L1 problem** or **Own L2 group** opens the **OWE this journey** draft for that exact level. The same action works at deeper levels. The draft records the proposed owner, customer outcome, success proof, and optional timeframe. One employee can save separate parent and child drafts. Publishing and approval remain separate workflow work.

The same problem can lead to several outcome drafts at different stages. If a relevant monitor already exists, show its owner and status on the subgroup and offer **Open monitor**.

## First slice for review

Review the Motor example with three customer-reported subclusters and an unclassified bucket. The PM can reconcile counts to the parent, check linkage coverage, trace a group to its sample evidence, and save a separate inactive outcome draft at any level from L1 down.
