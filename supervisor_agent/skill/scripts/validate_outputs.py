#!/usr/bin/env python3
"""Validate journey-supervisor run outputs against the supervision output contract.

Usage:
    python3 validate_outputs.py supervisor_agent/runs/<run_id>

Checks (see reference/output-contract.md):
  - required files present and non-empty; every *.json parses
  - run_manifest.json: schema_version, mode vocabulary, source_analyst_run
    present, listed outputs exist
  - task_ledger.json: header keys, mode vocabulary, task status vocabulary,
    one task per unique case_ref, evidence refs resolve (supervision run,
    analyst run, or journey dir), prohibited actions present on every task,
    assignment_history append-only shape, resolution shape
  - draft_only consistency: no assigned/alerted task while mode is
    draft_only; active mode requires resolved assignees for assigned tasks
  - breach/money-moved findings must route to human_specialist (when
    source analyst run is available to cross-check)
  - assignment_queue.csv: fixed header, rows match ledger tasks
  - recheck_log.json: probe recorded per recheck; prohibited probes never
    appear (payment /verify, /details, proposal V2)
  - escalations.json: reason vocabulary, task ids exist in ledger
  - supervision_summary.md: required sections, no unfilled {{...}}
    placeholders, relative links resolve
  - customer_deadline never silently set from unapproved sources (must be
    null or carry a source)

Exit code 0 when nothing failed (warnings allowed), 1 otherwise.
"""

import argparse
import csv
import json
import re
import subprocess
import sys
from pathlib import Path

REQUIRED_FILES = [
    "supervision_summary.md",
    "task_ledger.json",
    "assignment_queue.csv",
    "recheck_log.json",
    "escalations.json",
    "run_manifest.json",
]

TASK_STATUSES = {
    "draft_unassigned", "assigned", "in_progress", "reassigned",
    "resolved_progressed", "resolved_by_assignee", "escalated", "closed_jm",
}
MODES = {"active", "draft_only"}
ESCALATION_REASONS = {
    "task_deadline_approaching", "uncertainty", "conflicting_evidence",
    "unresolved_owner", "analyst_escalation_reason",
}
ESCALATION_TARGETS = {"journey_manager", "human_specialist"}

TASK_REQUIRED_KEYS = [
    "task_id", "case_ref", "journey", "source_run", "status", "title",
    "description", "assignee_type", "assignee", "owner_queue",
    "recovery_sla", "customer_deadline", "evidence_refs",
    "prohibited_actions", "assignment_history", "resolution", "escalation_ref",
]

CSV_HEADER = [
    "task_id", "case_ref", "status", "assignee_type", "assignee",
    "owner_queue", "recovery_sla_s", "customer_deadline", "escalated",
]

SUMMARY_SECTIONS = [
    "## Run overview", "## Task status", "## SLA health",
    "## Rechecks and resolutions", "## Escalations", "## Config gaps",
    "## Handoff notes",
]

HASH_RE = re.compile(r"^[0-9a-f]{64}$")

PROHIBITED_PROBE_PATTERNS = [
    "/verify", "/details", "proposalbuilder/api/v2/proposals",
    "refresh_state", "webhook", "/callbacks",
]
MIN_PROHIBITED_ACTIONS = ["financial", "issuance", "callback", "customer"]

failures = []
warnings = []


def fail(msg):
    failures.append(msg)


def warn(msg):
    warnings.append(msg)


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"{Path(path).name}: cannot parse JSON ({exc})")
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", help="supervisor_agent/runs/<run_id>")
    args = parser.parse_args()

    run_dir = Path(args.output_dir)
    if not run_dir.is_dir():
        print(f"FAIL: {run_dir} is not a directory")
        sys.exit(1)

    def find_journey_dir(start):
        for cand in [start, *start.parents]:
            if list(cand.glob("*_Journey.md")):
                return cand
        return None

    journey_dir = find_journey_dir(run_dir)
    if journey_dir is None:
        warn("no *_Journey.md found above the run dir; evidence resolution limited to run + analyst dirs")

    for name in REQUIRED_FILES:
        p = run_dir / name
        if not p.is_file() or p.stat().st_size == 0:
            fail(f"missing or empty required file: {name}")

    # ---- run_manifest.json ----
    manifest = load_json(run_dir / "run_manifest.json") if (run_dir / "run_manifest.json").is_file() else None
    if manifest is not None:
        if not manifest.get("schema_version"):
            fail("run_manifest.json: schema_version missing")
        if manifest.get("mode") not in MODES:
            fail(f"run_manifest.json: mode must be one of {sorted(MODES)}")
        if not manifest.get("source_analyst_run"):
            fail("run_manifest.json: source_analyst_run missing")
        for out in manifest.get("outputs", []):
            if not (run_dir / out).is_file():
                fail(f"run_manifest.json: listed output missing: {out}")
        if manifest.get("validator", {}).get("status") != "pass":
            fail("run_manifest.json: validator.status must be 'pass' once validation succeeds")

    mode = (manifest or {}).get("mode")
    handoff_policy = (manifest or {}).get("handoff_policy", "legacy")
    if handoff_policy not in ("legacy", "risk_checkpoint_v1"):
        fail("run_manifest.json: unknown handoff_policy")

    # ---- task_ledger.json ----
    ledger = load_json(run_dir / "task_ledger.json") if (run_dir / "task_ledger.json").is_file() else None
    tasks = []
    task_ids = set()
    case_refs = set()
    analyst_dir = None
    if ledger is not None:
        if not ledger.get("schema_version"):
            fail("task_ledger.json: schema_version missing")
        if ledger.get("mode") not in MODES:
            fail(f"task_ledger.json: mode must be one of {sorted(MODES)}")
        analyst_run = ledger.get("source_analyst_run")
        candidates = [
            run_dir.parent.parent / "analyst_agent" / "runs" / analyst_run,
            run_dir.parent.parent.parent / "analyst_agent" / "runs" / analyst_run,
        ]
        for cand in candidates:
            if (cand / "case_findings.json").is_file():
                analyst_dir = cand
                break
        tasks = ledger.get("tasks")
        if not isinstance(tasks, list) or (not tasks and handoff_policy == "legacy"):
            fail("task_ledger.json: tasks must be a list (non-empty for legacy policy)")
            tasks = []
        for i, t in enumerate(tasks):
            label = f"task_ledger.json: task[{i}]"
            missing = [k for k in TASK_REQUIRED_KEYS if k not in t]
            if missing:
                fail(f"{label}: missing keys {missing}")
            tid = t.get("task_id")
            if not tid or tid in task_ids:
                fail(f"{label}: duplicate or missing task_id {tid!r}")
            task_ids.add(tid)
            ref = t.get("case_ref")
            if not ref or not HASH_RE.match(ref):
                fail(f"{label}: case_ref must be a 64-hex pseudonym, got {ref!r}")
            if ref in case_refs:
                fail(f"{label}: more than one task for case {ref[:12]} — one task per actionable finding")
            case_refs.add(ref)
            if t.get("status") not in TASK_STATUSES:
                fail(f"{label}: status '{t.get('status')}' not allowed")
            if not (t.get("description") or "").strip():
                fail(f"{label}: description must carry the analyst basis/next_check verbatim")
            pa = " ".join(t.get("prohibited_actions", [])).lower()
            if not all(m in pa for m in MIN_PROHIBITED_ACTIONS):
                fail(f"{label}: prohibited_actions must include financial, issuance, callback, customer items")
            hist = t.get("assignment_history", [])
            if not isinstance(hist, list):
                fail(f"{label}: assignment_history must be a list")
            for h in hist:
                if not isinstance(h, dict) or not {"at", "from", "to", "reason"} <= set(h):
                    fail(f"{label}: assignment_history entries need at/from/to/reason")
            if t.get("status") in ("resolved_progressed", "resolved_by_assignee"):
                res = t.get("resolution")
                if not isinstance(res, dict) or not res.get("evidence_refs"):
                    fail(f"{label}: resolved tasks need resolution.evidence_refs")
                for ev in res.get("evidence_refs", []):
                    if not any((d / ev).is_file() for d in (run_dir, analyst_dir, journey_dir) if d):
                        fail(f"{label}: resolution evidence does not resolve: {ev}")
            sla = t.get("recovery_sla")
            if sla is not None and not isinstance(sla, dict) or (isinstance(sla, dict) and "duration_s" not in sla and sla is not None):
                fail(f"{label}: recovery_sla must be an object with duration_s or null")
            cd = t.get("customer_deadline")
            if cd is not None and not (isinstance(cd, dict) and "source" in cd):
                fail(f"{label}: customer_deadline, when set, must cite its approved source")
            # draft_only consistency
            if mode == "draft_only" and t.get("status") not in ("draft_unassigned",):
                fail(f"{label}: draft_only mode forbids status '{t.get('status')}'")
            if mode == "active" and t.get("status") in ("assigned", "in_progress", "reassigned"):
                if not t.get("assignee") or t.get("assignee") == "unassigned_pending_jm":
                    fail(f"{label}: active mode task lacks a concrete assignee")
            if t.get("assignee") == "unassigned_pending_jm" and t.get("status") not in ("draft_unassigned", "escalated"):
                fail(f"{label}: pending-JM assignment requires draft or escalated status")

    # ---- cross-check against analyst run ----
    findings_doc = load_json(analyst_dir / "case_findings.json") if analyst_dir else None
    ACTIONABLE_CLASSES = {"open", "at_risk", "breach",
                          "money_moved_without_recorded_capture", "evidence_insufficient"}
    if handoff_policy == "risk_checkpoint_v1" and not analyst_dir:
        fail("risk checkpoint policy requires the source analyst run")
    if handoff_policy == "risk_checkpoint_v1" and analyst_dir:
        validator = Path(__file__).resolve().parents[3] / "analyst_agent" / "skill" / "scripts" / "validate_outputs.py"
        result = subprocess.run([sys.executable, str(validator), str(analyst_dir)], capture_output=True, text=True)
        if result.returncode != 0:
            fail("risk checkpoint policy requires a validator-green analyst run: " + result.stdout.strip())
    if findings_doc:
        actionable = {
            f["case_ref"]: f for f in findings_doc.get("findings", [])
            if f.get("supervision_handoff", {}).get("ready")
            and f.get("promise_class") in ACTIONABLE_CLASSES
        }
        if handoff_policy == "risk_checkpoint_v1":
            handoff_path = analyst_dir / "supervisor_handoff.json"
            risk = load_json(handoff_path) if handoff_path.is_file() else None
            if risk is None:
                fail("risk checkpoint policy requires supervisor_handoff.json")
                actionable = {}
            else:
                eligible = {h.get("case_ref"): h for h in risk.get("handoffs", [])}
                findings_by_ref = {f.get("case_ref"): f for f in findings_doc.get("findings", [])}
                actionable = {ref: findings_by_ref[ref] for ref in eligible if ref in findings_by_ref}
                if len(actionable) != len(eligible):
                    fail("risk handoff contains case not present in findings")
                for h in eligible.values():
                    if h.get("escalation_node") is not True or h.get("risk_status") not in ("at_risk", "breached"):
                        fail("risk handoff contains ineligible case")
        for ref, f in actionable.items():
            if ref not in case_refs:
                (fail if handoff_policy == "risk_checkpoint_v1" else warn)(f"actionable finding {ref[:12]} has no task in the ledger")
        for t in tasks:
            f = actionable.get(t.get("case_ref"))
            if not f:
                fail(f"task {t.get('task_id')}: case_ref not an actionable finding in the analyst run")
                continue
            if f.get("promise_class") in ("breach", "money_moved_without_recorded_capture") or (handoff_policy == "risk_checkpoint_v1" and eligible[t["case_ref"]].get("risk_status") == "breached"):
                if t.get("assignee_type") not in (None, "human_specialist"):
                    fail(f"task {t.get('task_id')}: {f.get('promise_class')} must route to human_specialist")
            if t.get("owner_queue") != f.get("owner_recommended"):
                fail(f"task {t.get('task_id')}: owner_queue diverges from analyst owner_recommended")

    # ---- assignment_queue.csv ----
    csv_path = run_dir / "assignment_queue.csv"
    if csv_path.is_file() and csv_path.stat().st_size > 0:
        with open(csv_path, encoding="utf-8", newline="") as fh:
            reader = csv.reader(fh)
            try:
                header = next(reader)
            except StopIteration:
                header = []
        if header != CSV_HEADER:
            fail(f"assignment_queue.csv: header must be {CSV_HEADER}, got {header}")
        with open(csv_path, encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        seen = set()
        for i, row in enumerate(rows):
            tid = row.get("task_id")
            if tid not in task_ids:
                fail(f"assignment_queue.csv: row {i + 1} task_id {tid!r} not in ledger")
            seen.add(tid)
            if row.get("status") != next((t.get("status") for t in tasks if t.get("task_id") == tid), None):
                fail(f"assignment_queue.csv: row {i + 1} status diverges from ledger")
        if task_ids and seen != task_ids:
            fail("assignment_queue.csv: missing rows for some ledger tasks")

    # ---- recheck_log.json ----
    recheck = load_json(run_dir / "recheck_log.json") if (run_dir / "recheck_log.json").is_file() else None
    if recheck is not None:
        for i, rc in enumerate(recheck.get("rechecks", [])):
            label = f"recheck_log.json: rechecks[{i}]"
            if rc.get("task_id") not in task_ids:
                fail(f"{label}: task_id not in ledger")
            if not rc.get("probe"):
                fail(f"{label}: probe must be recorded (use 'none_available')")
            probe_l = (rc.get("probe") or "").lower()
            if any(p in probe_l for p in PROHIBITED_PROBE_PATTERNS):
                fail(f"{label}: probe appears to be a prohibited state-changing GET: {rc.get('probe')}")
            if rc.get("finding") not in ("advanced", "no_progress", "evidence_insufficient"):
                fail(f"{label}: finding must be advanced|no_progress|evidence_insufficient")

    # ---- escalations.json ----
    esc = load_json(run_dir / "escalations.json") if (run_dir / "escalations.json").is_file() else None
    if esc is not None:
        for i, e in enumerate(esc.get("escalations", [])):
            label = f"escalations.json: escalations[{i}]"
            if e.get("task_id") not in task_ids:
                fail(f"{label}: task_id not in ledger")
            if e.get("reason") not in ESCALATION_REASONS:
                fail(f"{label}: reason '{e.get('reason')}' not in fixed vocabulary")
            target = e.get("to")
            if target not in ESCALATION_TARGETS and not target.endswith("_queue"):
                fail(f"{label}: target '{target}' not allowed")
            if not (e.get("required_decision") or "").strip():
                fail(f"{label}: required_decision missing")
            if e.get("escalation_id") and not e.get("evidence_refs"):
                warn(f"{label}: no evidence refs attached")

    # ---- supervision_summary.md ----
    summary_path = run_dir / "supervision_summary.md"
    if summary_path.is_file():
        text = summary_path.read_text(encoding="utf-8")
        for section in SUMMARY_SECTIONS:
            if section not in text:
                fail(f"supervision_summary.md: missing required section '{section}'")
        if re.search(r"\{\{.*?\}\}", text):
            fail("supervision_summary.md: unfilled {{...}} placeholders remain")
        for link in re.findall(r"\]\(([^)#\s]+)\)", text):
            if link.startswith("http"):
                continue
            if not (run_dir / link).is_file():
                warn(f"supervision_summary.md: link target does not resolve: {link}")

    # ---- report ----
    if warnings:
        print("WARNINGS:")
        for w in warnings:
            print(f"  - {w}")
    if failures:
        print("FAILURES:")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("OK: supervision run outputs pass the output contract")


if __name__ == "__main__":
    main()
