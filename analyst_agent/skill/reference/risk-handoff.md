# Journey-history risk handoff (opt-in)

This extension adds an offline, deterministic **proposal**, not a live
forecast service, state-machine write, scheduler, API call or approval system.
Existing `case_findings.json` and its legacy handoff retain their semantics.
Run it only after producing the usual analyst artifacts:

```
python3 analyst_agent/skill/scripts/risk_handoff.py analyst_agent/runs/<run_id>
python3 analyst_agent/skill/scripts/validate_outputs.py analyst_agent/runs/<run_id>
```

Prepare `risk_input.json` in the same run directory. Record the four resulting
filenames in the manifest's `outputs`. The validator rebuilds the four files
and compares them, checks coverage of all findings, and checks node, owner and
evidence-file references. Old runs without the extension remain unchanged.
The command refuses to overwrite existing outputs. Source evidence, approvals,
freshness and normalization must be independently reviewed: the validator
checks consistency, **not authenticity** of attestations or model validity.

## Normalized input

Use `schema_version: "1.0"`, `run_id`, `journey`, matching `mode`, an ISO-8601
timezone-aware `as_of`, and `input_ref: "risk_input.json"`. `cases` contains
one entry per finding, including completed cases; `history` contains comparison
landmarks. All case references are existing 64-character salted hashes, never
raw identifiers, PII or salts. `policy` is the approved version-specific
policy; missing/unapproved decisions remain null, never inferred. Use the
example in `templates/risk_input_template.json` as a shape, not an approval.

Each case includes `case_ref`, `journey_version`, `node`, `obligation`,
`history_key`, `history_ref`, `evidence_refs`, `evidence_fresh`,
`completion_verified`, `breach_verified`, `breach_rule_ref`, `deadline`,
`owner_recommended`, `next_check` and optional `safety_review_reason`.
Booleans can be null when unknown. `deadline` is null or contains `approved`,
`approval_ref`, `anchor_ref`, timezone-aware `anchor_at` and `duration_s`.
The anchor and duration must come from the relevant approved obligation, not
an observed percentile. `breach_verified` attests that the mapped breach rule
and all relevant arms were checked; a deadline alone is insufficient. Evidence
and history refs must resolve as files in the run or journey directory.
`next_check` describes the evidence gap; the generated immediate action is a
conservative human review, not an arbitrary action from the input.

`history_key` is produced by the separately approved feature policy from
evidenced path, prior dwell times, current dwell, retries, branch, segment and
waiting party as appropriate; it must not contain PII. Comparable observations
match this key, node, journey version and obligation exactly. Never substitute
a generic end-to-end percentile. If the history needed to build the key is
unknown, set it null. Each history record contains a pseudonymous `case_ref`,
`journey_version`, `node`, `obligation`, `history_key`, timezone-aware
`landmark_at`, `duration_s` from that landmark, and `outcome`:
`completed`, `competing` (a mutually exclusive outcome that does not satisfy
this obligation), or `censored` (still open/lost to observation). Include
all eligible completed **and open** cases, with one landmark per comparison
case. Inputs must end by the cutoff; the evaluated case is excluded.
`history_source_ref` identifies the evidence file for those landmarks and
must resolve when history is present. `as_of` matches the findings cutoff
when one is recorded. Store and access normalized per-case history only under
the applicable data-access policy.

## Forecast and decision

When the approved policy supplies a validated model reference, feature-policy
reference, probability-of-breach threshold, minimum comparable sample, and
minimum cases still under observation at the prediction horizon, the script
estimates completion-before-deadline via the Aalen–Johansen cumulative
incidence estimator. Events at the deadline count as completed; at a tie,
events occur before censoring. Competing outcomes remain failures to complete
this *particular* obligation, not automatically breaches of a disjunctive
customer promise. Encode and validate an appropriate promise-level outcome or
evaluate the separately approved obligations instead. The estimator assumes
independent censoring conditional on the matching features and representative,
exchangeable cases. It has no confidence interval or built-in calibration:
external validation and uncertainty limits must be part of policy approval.
If sample or horizon support is inadequate, the forecast is unavailable.

Fresh verified completion wins. A fresh, evidenced, explicitly verified breach
after the approved deadline becomes `breached`; elapsed deadline without the
mapped breach confirmation becomes `forecast_unavailable`. Before the
deadline, a validated forecast gives `at_risk` when `1 - probability` meets
the approved threshold; otherwise `not_flagged`. Missing facts never imply
safety. No fixed warning window exists. The result is evaluated separately
from the existing mapper-aligned promise class.

## Outputs and operational boundaries

- `risk_evaluations.json`: one evaluation per case, including reason and
  forecast sample/support. `supervisor_handoff.json`: only `at_risk` or
  `breached` cases at an approved node in the approved journey version.
- `forecast_review.json`: unavailable forecasts, confirmed breaches outside
  selected nodes, and explicitly identified safety exceptions, including
  money-moved-without-recorded-capture. These are not silently sent to the
  risk Supervisor queue. No automatic bypass is implied.
- `state_machine_recheck_plan.json`: one proposal for every non-completed
  case, including non-flagged ones. `next_check_at` is null unless monitoring
  is activated and the policy, cadence and side-effect-verified probe are
  approved. Each record is `proposal_only`; no registration is claimed.
  Recheck policies and probe approvals do not authorize a call or write by
  the Analyst. An independently approved adapter must authenticate, map the
  pseudonym securely, persist idempotently, schedule, handle retries and
  record execution. No such adapter is implemented here.

For cross-run deduplication use an approved stable identity or secure mapping,
journey/obligation/issue key and an atomic task-system upsert. Per-run salted
hashes alone are not stable identifiers. Until those facilities are approved,
do not claim active deduplication or assignment.
