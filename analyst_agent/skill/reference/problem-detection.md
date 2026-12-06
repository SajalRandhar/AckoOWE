# Problem detection (optional fleet-level pass)

Inherits the segmentation method from `skills/analyst/SKILL.md` (branch
`skill_folder_upload`, Parth/Prabhat) and binds it to this skill's evidence
and handoff contract. Run it **after** Step 5/6 — it aggregates per-case
findings; it never changes them. Schema impact is additive: an optional
`problems` array in `promise_rollup.json` (or a sibling `problems.json`);
`schema_version` stays `1.0` until downstream modules agree on a bump.

## 1. Group

Take the actionable cases from Step 5 (`open` with overdue-applicable step,
`at_risk`, `breach`, `money_moved_without_recorded_capture`,
`evidence_insufficient` with a named blocker). Group them by
`blocked_transition` (e.g. `pi_scheduled -> pi_approved`).

**Abstain from naming a problem** when fewer than the approved minimum
(default 3) actionable cases share a transition — they remain per-case
findings in the queue, not a problem.

## 2. Baseline

Baseline = scoped runs that **passed through the same state** in the
lookback window (for exception states, the predecessor state) — never all
traffic. The lookback window is a **config parameter needing Journey
Manager approval**; record it per run. If no approved window exists, the
pass reports `baseline_unavailable` and stops after grouping.

## 3. Segment with lift tables

For every dimension available in the evidence (payment method, add-ons, KYC
status, email domain, app version, city, vehicle segment, channel, emitting
handler, error signature after state entry — plus the journey's own
version/channel), compute per segment:

| Metric | Meaning |
|---|---|
| `coverage` | share of stuck runs in the transition carrying this value |
| `baseline` | share of baseline (same-state) runs carrying this value |
| `lift` | `coverage ÷ baseline` |

Keep a segment only when `coverage ≥ threshold_min` **and**
`lift ≥ threshold_lift` (defaults from the approved config; the upstream
skill's 60% / 1.5× are illustrative, not baked-in SLAs). Unapproved
thresholds → report the tables descriptively and classify `unknown`.

The best **customer attribute** names the segment; the best **code signal**
(emitting handler flagged as a dead end by the map's §3 inventory, or an
error signature with `file:line` from approved logs) names the candidate
cause.

**Peel and repeat once:** remove the matched runs and re-segment the
remainder — one blocked transition can hide two independent problems.

## 4. Classify

| Class | Rule |
|---|---|
| `code_defect` | An error signature, or a handler/route the journey map §3 flags as unverified/dead-end, separates stuck from baseline. |
| `operational` | A designed exception (KYC mismatch, bounced email, inspection no-show) with an explicit reason on the event needs a person. |
| `unknown` | No separating signal — route to human investigation. |

Every classification cites its evidence (results files, map §3/§4 rows, log
references) under the same provenance rules as per-case findings.

## 5. Size impact

Per problem: open customers affected, value at risk (from approved evidence
only), oldest wait observed, and support contacts when an approved
`tickets.read` source exists. Missing sources are named gaps, not zeros.

## 6. Confidence

Report per problem, with its basis, using an **approved** formula. The
upstream skill's shape is a reasonable default proposal:

```
confidence = 0.4 + 0.3·coverage
                 + 0.15·min(lift, 5)/5
                 + 0.10 (code/log evidence present)
                 + 0.05 (stuck n ≥ 10), capped at 0.97
```

Until the Journey Manager approves the formula and weights, report the raw
inputs (`coverage`, `lift`, `n`, evidence present) and mark confidence
`proposed` — never present it as an approved score.

## 7. Verify after a fix

When a fix ships, re-run the same segmentation on the **post-deploy cohort**:
same segment, same blocked transition, cases that entered the state **after**
the deploy. Verified only with the approved margin (upstream default
proposal: ≥ 3 healthy, 0 stuck) **and** source-evidence confirmation for
code defects. Record the verdict in a decision record; a problem closes only
when every affected customer has advanced on proof.

## 8. Decision records

Emit one decision record per new problem and per post-fix verification:
problem id, transition, segment, class, evidence, impact, confidence (with
basis), owner recommendation via the normal owner-mapping rules, and the
abstain/verify verdict. Store as `problems.json` or an optional array in
`promise_rollup.json`; reference from `analysis_summary.md` (the validator
fails orphan evidence files).
