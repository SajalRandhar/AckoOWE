#!/usr/bin/env python3
"""Validate journey-analyst run outputs against the analyst output contract.

Usage:
    python3 validate_outputs.py analyst_agent/runs/<run_id>

Checks (see reference/output-contract.md):
  - required files present and non-empty
  - every *.json parses
  - run_manifest.json: schema_version, mode vocabulary, salt_used false,
    listed outputs exist
  - case_findings.json: header keys, fixed promise_class vocabulary, required
    per-finding keys, evidence source_file resolves (in run dir or journey
    dir), deadline_status vocabulary, supervision_handoff shape
  - promise_rollup.json: fixed class keys, at_risk and breach retained even
    when zero, class sum == scoped_journeys
  - overdue_queue.csv: fixed header, one row per actionable case, case refs
    exist in case_findings.json
  - analysis_summary.md: required sections, no unfilled {{...}} placeholders
  - no orphan evidence files: every new *_results.json in the run dir is
    referenced from analysis_queries.sql or analysis_summary.md

Exit code 0 when nothing failed (warnings allowed), 1 otherwise.
"""

import argparse
import csv
import json
import re
import sys
from pathlib import Path
from risk_handoff import FILES as RISK_FILES, build as build_risk, timestamp as risk_timestamp

REQUIRED_FILES = [
    "analysis_summary.md",
    "case_findings.json",
    "promise_rollup.json",
    "overdue_queue.csv",
    "analysis_queries.sql",
    "run_manifest.json",
]

PROMISE_CLASSES = [
    "met_fulfilment",
    "met_compensation_provisional",
    "open",
    "at_risk",
    "breach",
    "no_capture_attempts_failed",
    "no_capture_open_abandoned",
    "money_moved_without_recorded_capture",
    "evidence_insufficient",
]

DEADLINE_STATUSES = {
    "within_deadline",
    "overdue",
    "at_risk",
    "no_approved_deadline",
    "not_applicable",
}

MODES = {"retrospective", "monitoring"}

FINDING_REQUIRED_KEYS = [
    "case_ref",
    "journey_key",
    "version_channel",
    "mode",
    "promise_class",
    "class_basis",
    "last_evidenced_state",
    "last_evidence_tier",
    "applicable_next_transition",
    "blocked_transition",
    "stuck_matrix_row",
    "deadline_status",
    "deadline_detail",
    "evidence",
    "evidence_needed",
    "owner_recommended",
    "owner_basis",
    "next_check",
    "uncertainties",
    "escalation_reason",
    "supervision_handoff",
]

EVIDENCE_REQUIRED_KEYS = ["source_file", "case_hash", "observed_at"]

CSV_HEADER = [
    "case_ref",
    "promise_class",
    "last_evidenced_state",
    "blocked_transition",
    "deadline_status",
    "owner_recommended",
    "next_check",
    "evidence_refs",
]

SUMMARY_SECTIONS = [
    "## Run overview",
    "## Promise rollup",
    "## Top blocked transitions",
    "## Unresolved owners",
    "## Evidence and limitations",
    "## Config gaps",
    "## Handoff notes",
]

HASH_RE = re.compile(r"^[0-9a-f]{64}$")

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
        fail(f"{path.name}: cannot parse JSON ({exc})")
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", help="journey_dir/analysis/<run_id>")
    args = parser.parse_args()

    run_dir = Path(args.output_dir)
    if not run_dir.is_dir():
        print(f"FAIL: {run_dir} is not a directory")
        sys.exit(1)

    def find_journey_dir(start):
        """Walk up from the run dir to the nearest dir holding a journey map."""
        for cand in [start, *start.parents]:
            if list(cand.glob("*_Journey.md")):
                return cand
        return start.parent

    journey_dir = find_journey_dir(run_dir)
    if journey_dir == run_dir.parent and not list(journey_dir.glob("*_Journey.md")):
        warn(f"journey dir {journey_dir} has no *_Journey.md; check journey_dir resolution")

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
        if manifest.get("salt_used") is not False:
            fail("run_manifest.json: salt_used must be false; the analyst never handles the salt")
        if manifest.get("validator", {}).get("status") != "pass":
            fail("run_manifest.json: validator.status must be 'pass' once validation succeeds")
        for out in manifest.get("outputs", []):
            if not (run_dir / out).is_file():
                fail(f"run_manifest.json: listed output missing: {out}")

    # ---- case_findings.json ----
    findings_doc = load_json(run_dir / "case_findings.json") if (run_dir / "case_findings.json").is_file() else None
    case_refs = set()
    if findings_doc is not None:
        if not findings_doc.get("schema_version"):
            fail("case_findings.json: schema_version missing")
        if findings_doc.get("mode") not in MODES:
            fail(f"case_findings.json: mode must be one of {sorted(MODES)}")
        findings = findings_doc.get("findings")
        if not isinstance(findings, list) or not findings:
            fail("case_findings.json: findings must be a non-empty list")
            findings = []
        for i, f in enumerate(findings):
            label = f"case_findings.json: finding[{i}]"
            missing = [k for k in FINDING_REQUIRED_KEYS if k not in f]
            if missing:
                fail(f"{label}: missing keys {missing}")
            if f.get("promise_class") not in PROMISE_CLASSES:
                fail(f"{label}: promise_class '{f.get('promise_class')}' not in fixed vocabulary")
            if f.get("deadline_status") not in DEADLINE_STATUSES:
                fail(f"{label}: deadline_status '{f.get('deadline_status')}' not allowed")
            if f.get("mode") not in MODES:
                fail(f"{label}: mode '{f.get('mode')}' not allowed")
            if f.get("last_evidence_tier") not in {"verified", "observed", "unknown"}:
                fail(f"{label}: last_evidence_tier must be verified|observed|unknown")
            if f.get("owner_recommended") in (None, ""):
                fail(f"{label}: owner_recommended must be a queue name or 'unresolved'")
            ref = f.get("case_ref")
            if not ref or not HASH_RE.match(ref):
                fail(f"{label}: case_ref must be a 64-hex salted-hash pseudonym, got {ref!r}")
            if ref in case_refs:
                fail(f"{label}: duplicate case_ref {ref}")
            case_refs.add(ref)
            handoff = f.get("supervision_handoff")
            if not isinstance(handoff, dict) or "ready" not in handoff or "blocked_by" not in handoff:
                fail(f"{label}: supervision_handoff must be an object with ready and blocked_by")
            # optional additive fields (schema_version stays 1.0)
            conf = f.get("confidence")
            if conf is not None:
                if not isinstance(conf, dict) or "status" not in conf or "basis" not in conf:
                    fail(f"{label}: confidence must be an object with value, status, basis")
                elif conf.get("status") == "approved" and conf.get("value") is None:
                    fail(f"{label}: confidence status 'approved' requires a numeric value")
                elif conf.get("value") is not None and conf.get("status") != "approved":
                    fail(f"{label}: confidence value must be null while status is 'proposed'")
            if f.get("deadline_status") == "overdue" and f.get("deadline_detail") in (None, {}):
                fail(f"{label}: overdue requires deadline_detail from an approved deadline")
            if f.get("promise_class") == "breach" and not f.get("escalation_reason"):
                fail(f"{label}: breach findings must carry an escalation_reason (human specialist)")
            evidence = f.get("evidence", [])
            if f.get("promise_class") not in ("evidence_insufficient",) and not evidence:
                fail(f"{label}: non-evidence_insufficient classes need at least one evidence item")
            for j, ev in enumerate(evidence):
                for k in EVIDENCE_REQUIRED_KEYS:
                    if k not in ev:
                        fail(f"{label}: evidence[{j}] missing key {k}")
                src = ev.get("source_file", "")
                if src and not (run_dir / src).is_file() and not (journey_dir / src).is_file():
                    fail(f"{label}: evidence[{j}] source_file does not resolve: {src}")
            if f.get("last_evidence_tier") == "unknown" and f.get("promise_class") == "breach":
                fail(f"{label}: breach cannot rest on last_evidence_tier 'unknown'")

    # Opt-in risk outputs are reproducible from normalized input; legacy runs
    # contain none of these files and retain their original contract.
    risk_files = ["risk_input.json", *RISK_FILES]
    if any((run_dir / name).exists() for name in risk_files):
        if not all((run_dir / name).is_file() for name in risk_files):
            fail("risk handoff: risk_input.json and all four risk outputs are required together")
        else:
            risk_input = load_json(run_dir / "risk_input.json")
            try:
                expected = build_risk(risk_input)
                if risk_input.get("input_ref") != "risk_input.json":
                    fail("risk handoff: input_ref must be risk_input.json")
                if findings_doc and (risk_input.get("run_id") != findings_doc.get("run_id") or
                                     risk_input.get("journey") != findings_doc.get("journey") or
                                     risk_input.get("mode") != findings_doc.get("mode")):
                    fail("risk handoff: run, journey and mode must match case_findings.json")
                cutoff = (findings_doc or {}).get("cohort", {}).get("cutoff")
                if cutoff and risk_timestamp(risk_input.get("as_of")) != risk_timestamp(cutoff):
                    fail("risk handoff: as_of must match findings cohort cutoff")
                history_source = risk_input.get("history_source_ref")
                if history_source and not (run_dir / history_source).is_file() and not (journey_dir / history_source).is_file():
                    fail("risk handoff: history_source_ref must resolve to evidence")
                for case in risk_input.get("cases", []):
                    matching = next((f for f in (findings_doc or {}).get("findings", []) if f.get("case_ref") == case.get("case_ref")), {})
                    if matching.get("promise_class") in ("money_moved_without_recorded_capture", "evidence_insufficient") and not case.get("safety_review_reason"):
                        fail("risk handoff: safety exception requires a separate review reason")
                risk_refs = {c.get("case_ref") for c in risk_input.get("cases", [])}
                if risk_refs != case_refs:
                    fail("risk handoff: normalized cases must cover exactly the findings")
                findings_by_ref = {f.get("case_ref"): f for f in (findings_doc or {}).get("findings", [])}
                for case in risk_input.get("cases", []):
                    finding = findings_by_ref.get(case.get("case_ref"), {})
                    if case.get("node") != finding.get("last_evidenced_state"):
                        fail("risk handoff: current node must match last evidenced state")
                    if case.get("owner_recommended") != finding.get("owner_recommended"):
                        fail("risk handoff: owner must match the analyst finding")
                    for ref in case.get("evidence_refs", []):
                        if not (run_dir / ref).is_file() and not (journey_dir / ref).is_file():
                            fail(f"risk handoff: evidence file does not resolve: {ref}")
                    history_ref = case.get("history_ref")
                    if history_ref and not (run_dir / history_ref).is_file() and not (journey_dir / history_ref).is_file():
                        fail(f"risk handoff: history reference does not resolve: {history_ref}")
                for name in RISK_FILES:
                    actual = load_json(run_dir / name)
                    if actual != expected[name]:
                        fail(f"risk handoff: {name} differs from reproducible evaluation")
                outputs = (manifest or {}).get("outputs", [])
                if any(name not in outputs for name in RISK_FILES):
                    fail("risk handoff: all four outputs must be listed in run_manifest.json")
            except (ValueError, TypeError, KeyError, OverflowError) as exc:
                fail(f"risk handoff: invalid normalized input: {exc}")

    # ---- promise_rollup.json ----
    rollup = load_json(run_dir / "promise_rollup.json") if (run_dir / "promise_rollup.json").is_file() else None
    if rollup is not None:
        classes = rollup.get("classes", {})
        missing_classes = [c for c in PROMISE_CLASSES if c not in classes]
        if missing_classes:
            fail(f"promise_rollup.json: missing fixed classes {missing_classes} (at_risk and breach are retained even when zero)")
        unknown = [k for k in classes if k not in PROMISE_CLASSES]
        if unknown:
            fail(f"promise_rollup.json: unknown class keys {unknown}; class names must not be renamed")
        scoped = rollup.get("scoped_journeys")
        if isinstance(scoped, int) and classes:
            if sum(v for v in classes.values() if isinstance(v, int)) != scoped:
                fail(f"promise_rollup.json: class sum {sum(classes.values())} != scoped_journeys {scoped}")
        if rollup.get("reconciliation", {}).get("sum_matches_scoped") is not True:
            fail("promise_rollup.json: reconciliation.sum_matches_scoped must be true")
        problems = rollup.get("problems")
        if problems is not None:
            if not isinstance(problems, list):
                fail("promise_rollup.json: problems must be a list when present")
            for i, prob in enumerate(problems):
                plabel = f"promise_rollup.json: problems[{i}]"
                for k in ("problem_id", "blocked_transition", "class", "evidence"):
                    if k not in prob:
                        fail(f"{plabel}: missing key {k}")
                if prob.get("class") not in {"code_defect", "operational", "unknown"}:
                    fail(f"{plabel}: class must be code_defect|operational|unknown")
                conf = prob.get("confidence")
                if conf is not None and conf.get("status") == "approved" and conf.get("value") is None:
                    fail(f"{plabel}: confidence status 'approved' requires a numeric value")
                for ev in prob.get("evidence", []):
                    if not (run_dir / ev).is_file() and not (journey_dir / ev).is_file():
                        fail(f"{plabel}: evidence file does not resolve: {ev}")
        # cross-check rollup against findings
        if case_refs:
            from collections import Counter
            observed = Counter(
                f.get("promise_class")
                for f in (findings_doc or {}).get("findings", [])
            )
            for c in PROMISE_CLASSES:
                if classes.get(c, 0) != observed.get(c, 0):
                    fail(f"promise_rollup.json: class '{c}' = {classes.get(c, 0)} but case_findings.json has {observed.get(c, 0)}")

    # ---- overdue_queue.csv ----
    csv_path = run_dir / "overdue_queue.csv"
    if csv_path.is_file() and csv_path.stat().st_size > 0:
        with open(csv_path, encoding="utf-8", newline="") as fh:
            reader = csv.reader(fh)
            try:
                header = next(reader)
            except StopIteration:
                header = []
        if header != CSV_HEADER:
            fail(f"overdue_queue.csv: header must be {CSV_HEADER}, got {header}")
        with open(csv_path, encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        for i, row in enumerate(rows):
            if case_refs and row.get("case_ref") not in case_refs:
                fail(f"overdue_queue.csv: row {i + 1} case_ref not in case_findings.json")
            if row.get("owner_recommended") in (None, ""):
                fail(f"overdue_queue.csv: row {i + 1} owner_recommended empty (use 'unresolved')")
    elif "overdue_queue.csv" in REQUIRED_FILES:
        warn("overdue_queue.csv empty or missing; expected at least a header when actionable cases exist")

    # ---- analysis_summary.md ----
    summary_path = run_dir / "analysis_summary.md"
    if summary_path.is_file():
        text = summary_path.read_text(encoding="utf-8")
        for section in SUMMARY_SECTIONS:
            if section not in text:
                fail(f"analysis_summary.md: missing required section '{section}'")
        if re.search(r"\{\{.*?\}\}", text):
            fail("analysis_summary.md: unfilled {{...}} placeholders remain")
        queries_text = (
            (run_dir / "analysis_queries.sql").read_text(encoding="utf-8")
            if (run_dir / "analysis_queries.sql").is_file()
            else ""
        )
        for rf in run_dir.glob("*_results.json"):
            if rf.name not in text and rf.name not in queries_text:
                fail(f"orphan evidence file: {rf.name} not referenced from analysis_summary.md or analysis_queries.sql")
        # relative links in the summary must resolve
        for link in re.findall(r"\]\(([^)#\s]+)\)", text):
            if link.startswith("http"):
                continue
            if not (run_dir / link).is_file():
                warn(f"analysis_summary.md: link target does not resolve: {link}")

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
    print("OK: analyst run outputs pass the output contract")


if __name__ == "__main__":
    main()
