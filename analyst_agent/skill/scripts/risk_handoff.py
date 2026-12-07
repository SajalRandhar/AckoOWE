#!/usr/bin/env python3
"""Build an offline, opt-in risk handoff and recheck proposal from normalized evidence.

See reference/risk-handoff.md for the input contract and statistical limitations.
This program never calls an API, schedules a job, or writes to a state machine.
"""
import argparse
import json
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

FILES = ("risk_evaluations.json", "supervisor_handoff.json",
         "forecast_review.json", "state_machine_recheck_plan.json")
HASH = re.compile(r"^[0-9a-f]{64}$")


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("timestamp must be an ISO-8601 string with timezone")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"invalid timestamp: {value}") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("timestamp must include timezone")
    return dt.astimezone(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def approved(obj):
    return isinstance(obj, dict) and obj.get("approved") is True and isinstance(obj.get("approval_ref"), str) and bool(obj["approval_ref"].strip())


def incidence(rows, horizon):
    """Aalen-Johansen cumulative incidence of completion, censoring other outcomes.

    Competing events remove cases from the risk set without counting as completion;
    right-censoring is handled independently conditional on the comparison group.
    """
    survival, cumulative, at_risk = 1.0, 0.0, len(rows)
    for t in sorted({r["duration_s"] for r in rows if r["duration_s"] <= horizon}):
        group = [r for r in rows if r["duration_s"] == t]
        completed = sum(r["outcome"] == "completed" for r in group)
        events = sum(r["outcome"] in ("completed", "competing") for r in group)
        cumulative += survival * completed / at_risk
        survival *= 1 - events / at_risk
        at_risk -= len(group)
    return cumulative


def build(data):
    if not isinstance(data, dict) or data.get("schema_version") != "1.0":
        raise ValueError("input schema_version must be 1.0")
    for key in ("run_id", "journey", "input_ref"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ValueError(f"{key} is required")
    mode = data.get("mode")
    if mode not in ("retrospective", "monitoring"):
        raise ValueError("invalid mode")
    cutoff = timestamp(data.get("as_of"))
    policy = data.get("policy")
    if not isinstance(policy, dict):
        raise ValueError("policy must be an object")
    cases, history = data.get("cases"), data.get("history")
    if not isinstance(cases, list) or not isinstance(history, list):
        raise ValueError("cases and history must be lists")
    if history and (not isinstance(data.get("history_source_ref"), str) or not data["history_source_ref"].strip()):
        raise ValueError("history_source_ref is required for comparable evidence")
    policy_ok = approved(policy)
    if policy_ok and not policy.get("journey_version"):
        raise ValueError("approved checkpoint policy requires a journey_version")
    nodes = policy.get("escalation_nodes", [])
    if not isinstance(nodes, list) or any(not isinstance(n, str) or not n for n in nodes):
        raise ValueError("escalation_nodes must be a list of node names")
    model = policy.get("forecast")
    model_ok = approved(model) and model.get("validated") is True and bool(model.get("validation_ref")) and bool(model.get("feature_policy_ref"))
    if model_ok:
        threshold, minimum, support = model.get("risk_threshold"), model.get("min_comparable"), model.get("min_at_risk_at_horizon")
        if not number(threshold) or not 0 <= threshold <= 1 or type(minimum) is not int or minimum < 1 or type(support) is not int or support < 1:
            raise ValueError("approved forecast requires a probability threshold and positive sample/support minima")
    cadence, probe = policy.get("recheck"), policy.get("probe")
    cadence_ok = approved(cadence) and type(cadence.get("interval_s")) is int and cadence["interval_s"] > 0
    probe_ok = (approved(probe) and probe.get("side_effect_verified") is True
                and isinstance(probe.get("probe_id"), str) and bool(probe["probe_id"].strip())
                and not any(s in probe["probe_id"].lower() for s in ("/verify", "/details", "webhook", "callback", "proposalbuilder/api/v2/proposals", "refresh_state")))
    # Historical observations are landmarks, not full-journey terminal times.
    for row in history:
        if not isinstance(row, dict) or not isinstance(row.get("case_ref"), str) or not HASH.fullmatch(row["case_ref"]):
            raise ValueError("history case_ref must be a pseudonym")
        if row.get("outcome") not in ("completed", "competing", "censored") or not number(row.get("duration_s")) or row["duration_s"] < 0:
            raise ValueError("history requires nonnegative duration and valid outcome")
        start = timestamp(row.get("landmark_at"))
        if start + timedelta(seconds=row["duration_s"]) > cutoff:
            raise ValueError("history outcome/censoring exceeds analysis cutoff")
        if not all(isinstance(row.get(k), str) and row[k] for k in ("journey_version", "node", "obligation", "history_key")):
            raise ValueError("history comparison keys are required")
    keys = ("journey_version", "node", "obligation", "history_key")
    seen = set()
    evaluations, handoffs, reviews, rechecks = [], [], [], []
    for case in cases:
        if not isinstance(case, dict) or not isinstance(case.get("case_ref"), str) or not HASH.fullmatch(case["case_ref"]):
            raise ValueError("case_ref must be a pseudonym")
        ref = case["case_ref"]
        if ref in seen:
            raise ValueError("one case record per case_ref is supported")
        seen.add(ref)
        for flag in ("completion_verified", "breach_verified", "evidence_fresh"):
            if case.get(flag) is not None and type(case[flag]) is not bool:
                raise ValueError(f"{flag} must be true, false, or null")
        if not isinstance(case.get("evidence_refs"), list) or not all(isinstance(x, str) and x for x in case["evidence_refs"]):
            raise ValueError("case evidence_refs must be a list of references")
        if not isinstance(case.get("next_check"), str) or not case["next_check"].strip():
            raise ValueError("case next_check must describe a human review")
        if case.get("completion_verified") is True and case.get("breach_verified") is True:
            raise ValueError("conflicting completed and breach flags")
        deadline = case.get("deadline")
        deadline_ok = approved(deadline) and isinstance(deadline.get("anchor_ref"), str) and bool(deadline["anchor_ref"].strip())
        due = None
        if deadline_ok:
            anchor = timestamp(deadline.get("anchor_at"))
            duration = deadline.get("duration_s")
            if not number(duration) or duration < 0 or anchor > cutoff:
                raise ValueError("approved deadline needs a valid past anchor and nonnegative duration")
            due = anchor + timedelta(seconds=duration)
        selected = (policy_ok and case.get("journey_version") == policy.get("journey_version")
                    and case.get("node") in nodes and bool(case.get("node")))
        status, reason, probability, sample, support_count = "forecast_unavailable", None, None, None, None
        if case.get("completion_verified") is True and case.get("evidence_fresh") is True and case["evidence_refs"]:
            status = "completed"
        elif case.get("evidence_fresh") is not True or not case["evidence_refs"]:
            reason = "missing_or_stale_evidence"
        elif case.get("completion_verified") is not False:
            reason = "completion_unknown"
        elif not due:
            reason = "no_approved_deadline"
        elif cutoff >= due:
            if case.get("breach_verified") is True and case.get("breach_rule_ref"):
                status = "breached"
            else:
                reason = "elapsed_deadline_breach_rule_unverified"
        elif not model_ok:
            reason = "forecast_policy_unapproved_or_unvalidated"
        elif not all(isinstance(case.get(k), str) and case[k] for k in (*keys, "history_ref")):
            reason = "comparison_history_incomplete"
        else:
            matching = [r for r in history if r["case_ref"] != ref and all(r[k] == case[k] for k in keys)]
            # Multiple landmarks for one case would inflate the sample and violate independence.
            if len({r["case_ref"] for r in matching}) != len(matching):
                raise ValueError("duplicate comparable history landmarks per case")
            horizon = (due - cutoff).total_seconds()
            sample = len(matching)
            support_count = sum(r["duration_s"] >= horizon for r in matching)
            if sample < minimum or support_count < support:
                reason = "insufficient_comparable_evidence_or_horizon_support"
            else:
                probability = incidence(matching, horizon)
                status = "at_risk" if 1 - probability >= threshold else "not_flagged"
        entry = {"case_ref": ref, "journey_version": case.get("journey_version"), "current_node": case.get("node"),
                 "obligation": case.get("obligation"), "history_ref": case.get("history_ref"), "evidence_refs": case["evidence_refs"],
                 "deadline_at": iso(due) if due else None, "deadline_approval_ref": deadline.get("approval_ref") if due else None,
                 "escalation_node": selected, "risk_status": status, "reason": reason,
                 "forecast": {"completion_before_deadline_probability": probability, "comparable_n": sample,
                              "at_risk_at_horizon_n": support_count, "validation_ref": model.get("validation_ref") if model_ok else None},
                 "next_check": "Human review of the cited evidence and applicable obligation",
                 "owner_recommended": case.get("owner_recommended") or "unresolved"}
        evaluations.append(entry)
        if selected and status in ("at_risk", "breached"):
            handoffs.append(entry)
        if status == "forecast_unavailable" or (status == "breached" and not selected) or case.get("safety_review_reason"):
            reviews.append({"case_ref": ref, "risk_status": status, "reason": case.get("safety_review_reason") or reason or "breach_outside_selected_node"})
        if status != "completed":
            monitoring_ok = mode == "monitoring" and policy.get("activated") is True and bool(policy.get("activation_ref"))
            schedule_ok = monitoring_ok and policy_ok and cadence_ok and probe_ok
            gaps = []
            if mode != "monitoring": gaps.append("retrospective_only")
            elif not monitoring_ok: gaps.append("monitoring_not_activated")
            if not policy_ok: gaps.append("policy_unapproved")
            if not cadence_ok: gaps.append("no_approved_recheck_policy")
            if not probe_ok: gaps.append("no_approved_side_effect_verified_probe")
            rechecks.append({"case_ref": ref, "current_node": case.get("node"), "obligation": case.get("obligation"),
                             "risk_status": status, "evidence_refs": case["evidence_refs"], "as_of": iso(cutoff),
                             "next_check": "Human review of the cited evidence and applicable obligation", "probe_id": probe["probe_id"] if probe_ok else None,
                             "next_check_at": iso(cutoff + timedelta(seconds=cadence["interval_s"])) if schedule_ok else None,
                             "schedule_approval_ref": cadence["approval_ref"] if cadence_ok else None,
                             "probe_approval_ref": probe["approval_ref"] if probe_ok else None,
                             "status": "proposal_only", "gaps": gaps})
    header = {"schema_version": "1.0", "run_id": data["run_id"], "journey": data["journey"], "mode": mode,
              "as_of": iso(cutoff), "input_ref": data["input_ref"], "history_source_ref": data.get("history_source_ref"),
              "policy_approval_ref": policy.get("approval_ref") if policy_ok else None}
    return {"risk_evaluations.json": {**header, "evaluations": evaluations},
            "supervisor_handoff.json": {**header, "handoffs": handoffs},
            "forecast_review.json": {**header, "reviews": reviews},
            "state_machine_recheck_plan.json": {**header, "rechecks": rechecks}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads((args.run_dir / "risk_input.json").read_text(encoding="utf-8"))
        outputs = build(data)
        if any((args.run_dir / name).exists() for name in FILES):
            raise ValueError("output already exists; create a new run rather than overwriting")
        for name, content in outputs.items():
            with (args.run_dir / name).open("x", encoding="utf-8") as f:
                json.dump(content, f, indent=2, allow_nan=False)
                f.write("\n")
        print("Wrote risk handoff and recheck proposals; no API or state-machine calls made.")
    except (ValueError, OSError, OverflowError, TypeError) as exc:
        parser.exit(1, f"ERROR: {exc}\n")


if __name__ == "__main__":
    main()
