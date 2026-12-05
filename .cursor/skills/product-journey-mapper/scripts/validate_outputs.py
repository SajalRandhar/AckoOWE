#!/usr/bin/env python3
"""Validate journey-mapper outputs against the output contract.

Usage:
    python3 validate_outputs.py [output_dir]

`output_dir` is the journey artifact folder (the workspace root for the
motor exemplar, `journey-maps/<journey-slug>/` for later journeys).

Checks (see reference/output-contract.md):
  - required files present and non-empty; record-age SQL/results paired
  - document + draft naming and pairing (`<Domain>_<Journey>_Journey.md`
    with `<domain>_<journey>_draft.json`)
  - every *.json in the output dir parses
  - candidate CSV header and classification vocabulary
  - candidate_tables.json structure and count parity with the CSV
  - step_sla_results.json: interval arithmetic
    (valid + missing_end + negative_order == starting_cases), percentile
    null/monotonic rules, numbered unique labels
  - per-case files: 64-hex pseudonymous hashes, row and hash-set parity
    between all_case_timings.json and promise_case_classification.json,
    negative_order_interval_ids prefixes resolve to aggregate labels
  - promise_outcomes_results.json: promise_outcomes map agrees with the
    per-case promise_outcome counter; compensation-arm aggregates present
  - draft JSON: inactive (activate=false, approval=null, all
    production_bindings null), required keys, state-kind vocabulary,
    promise object with arm keys and settlement caveat, SLA not approved,
    referenced *_file values exist, no unfilled {{...}} placeholders,
    end_to_end figures match the warehouse results
  - mapping document: 7 numbered sections in order, status banner,
    disjunctive promise statement, mermaid graph with two promise-met
    terminals, every 'p50 Xs (p95 Ys, n=Z)' edge timing matches the
    results files, no unfilled {{...}} placeholders
  - no orphan evidence files: every *_results.json shipped in the output
    dir must be referenced from the document (added after the health
    mapping's v1 graph omitted the underwriting middle — see
    reference/middle-layer-discovery.md); local artifact links in the
    document must resolve

Exit code 0 when nothing failed (warnings allowed), 1 otherwise.
"""

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

REQUIRED_FILES = [
    "candidate_tables.json",
    "candidate_classification.csv",
    "journey_replay_ctes.sql",
    "replay_original.sql",
    "step_sla_analysis.sql",
    "step_sla_results.json",
    "all_case_timings.sql",
    "all_case_timings.json",
    "promise_outcomes.sql",
    "promise_case_classification.json",
    "promise_outcomes_results.json",
]

CSV_HEADER = ["bigquery_table", "table_type", "classification", "reason", "next_check"]

ALLOWED_CLASSIFICATIONS = {
    "core_replay",
    "support_candidate",
    "lineage_upstream",
    "telemetry_not_core",
    "derived_candidate",
    "unresolved_candidate",
}

BASE_KINDS = {
    "start",
    "intermediate",
    "attempt_exception",
    "conditional",
    "conditional_exception",
    "promise_risk",
    "fulfilled",
    "fulfilled_via_compensation",
    "compensation_initiated_in_primary",
    "exception",
}
KIND_ALIAS_PATTERNS = [
    re.compile(r"^fulfilled_via_[a-z0-9_]+$"),
    re.compile(r"^[a-z0-9_]+_initiated_in_[a-z0-9_]+$"),
]

EXPECTED_SECTIONS = {
    1: "Workflow and branches",
    2: "GBQ discovery",
    3: "Event",
    4: "Status checks",
    5: "Individual journey",
    6: "Guardrails",
    7: "Activation gates",
}

STEP_SLA_KEYS = [
    "label", "starting_cases", "valid_duration", "missing_end",
    "negative_order", "p50_s", "p80_s", "p90_s", "p95_s", "p99_s",
]

HASH_RE = re.compile(r"^[0-9a-f]{64}$")
PLACEHOLDER_RE = re.compile(r"\{\{[^}]{0,200}\}\}")
TRIPLE_RE = re.compile(
    r"p50\s+([\d,]+(?:\.\d+)?)s[^)\n]{0,40}\(p95\s+([\d,]+(?:\.\d+)?)s,\s*n=(\d+)\)"
)
PAIR_RE = re.compile(r"p50\s+([\d,]+(?:\.\d+)?)s\s*\(n=(\d+)\)")

PASSES, WARNS, FAILS = [], [], []


def ok(msg):
    PASSES.append(msg)


def warn(msg):
    WARNS.append(msg)


def fail(msg):
    FAILS.append(msg)


def to_num(value):
    """Parse BigQuery-style values: ints/floats or their string forms."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip().replace(",", "")
    if text == "":
        return None
    try:
        return float(text) if ("." in text or "e" in text.lower()) else int(text)
    except ValueError:
        return None


def norm(value):
    """Normalize a number for equality comparisons (2.0 -> 2)."""
    number = to_num(value)
    if number is None:
        return None
    as_float = float(number)
    return int(as_float) if as_float.is_integer() else as_float


def kind_ok(kind):
    return kind in BASE_KINDS or any(p.match(kind) for p in KIND_ALIAS_PATTERNS)


def check_required_files(out):
    missing = [name for name in REQUIRED_FILES if not (out / name).is_file()]
    empty = [name for name in REQUIRED_FILES
             if (out / name).is_file() and (out / name).stat().st_size == 0]
    for name in missing:
        fail(f"required file missing: {name}")
    for name in empty:
        fail(f"required file is empty: {name}")
    for results in sorted(out.glob("*_record_age_results.json")):
        sql = out / (results.name[:-len("_results.json")] + ".sql")
        if not sql.is_file():
            fail(f"record-age results {results.name} has no matching {sql.name}")
    if not missing and not empty:
        ok(f"required file set present in {out}")


def load_json_files(out):
    parsed = {}
    for path in sorted(out.glob("*.json")):
        try:
            parsed[path.name] = json.loads(path.read_text())
        except json.JSONDecodeError as exc:
            fail(f"{path.name}: invalid JSON ({exc})")
    if parsed:
        ok(f"all {len(parsed)} JSON files parse")
    return parsed


def check_candidate_csv(out, parsed):
    csv_path = out / "candidate_classification.csv"
    if not csv_path.is_file():
        return 0, None
    with csv_path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    if not rows:
        fail("candidate_classification.csv is empty")
        return 0, None
    if rows[0] != CSV_HEADER:
        fail(f"candidate_classification.csv header {rows[0]} != required {CSV_HEADER}")
    body = rows[1:]
    if not body:
        fail("candidate_classification.csv has no data rows")
        return 0, None
    bad_classes, short_rows, empty_tables = set(), 0, 0
    for row in body:
        if len(row) < len(CSV_HEADER):
            short_rows += 1
            continue
        if row[2] not in ALLOWED_CLASSIFICATIONS:
            bad_classes.add(row[2])
        if not row[0].strip():
            empty_tables += 1
    if short_rows:
        fail(f"candidate_classification.csv: {short_rows} rows have too few fields")
    if empty_tables:
        fail(f"candidate_classification.csv: {empty_tables} rows have an empty bigquery_table")
    if bad_classes:
        fail(f"candidate_classification.csv: classifications outside the contract vocabulary: {sorted(bad_classes)}")
    tables = parsed.get("candidate_tables.json")
    if isinstance(tables, list) and tables and len(tables) != len(body):
        fail(f"candidate_classification.csv has {len(body)} rows but candidate_tables.json lists {len(tables)} candidates")
    if isinstance(tables, list) and tables:
        bad = [
            t for t in tables
            if not isinstance(t, dict) or not {"table_schema", "table_name", "table_type"} <= set(t)
        ]
        if bad:
            fail("candidate_tables.json: rows missing table_schema/table_name/table_type")
        else:
            ok(f"candidate_classification.csv: {len(body)} candidates classified within the contract vocabulary")
    return len(body), tables


def check_step_sla(parsed):
    sla = parsed.get("step_sla_results.json")
    label_prefixes = set()
    if not isinstance(sla, list) or not sla:
        fail("step_sla_results.json must be a non-empty array")
        return label_prefixes
    arithmetic_bad = monotonic_bad = 0
    for row in sla:
        if not isinstance(row, dict) or not row.get("label"):
            fail("step_sla_results.json: row without a label")
            continue
        label = row["label"]
        missing = [k for k in STEP_SLA_KEYS if k not in row]
        if missing:
            fail(f"step_sla_results.json '{label}': missing keys {missing}")
            continue
        counts = [to_num(row[k]) for k in ("starting_cases", "valid_duration", "missing_end", "negative_order")]
        if None in counts:
            fail(f"step_sla_results.json '{label}': non-numeric counts")
        elif int(counts[1]) + int(counts[2]) + int(counts[3]) != int(counts[0]):
            arithmetic_bad += 1
            fail(
                f"step_sla_results.json '{label}': valid({int(counts[1])}) + missing_end({int(counts[2])}) "
                f"+ negative_order({int(counts[3])}) != starting_cases({int(counts[0])})"
            )
        percentiles = [to_num(row[f"p{p}_s"]) for p in (50, 80, 90, 95, 99)]
        valid = int(counts[1]) if counts[1] is not None else 0
        if valid == 0:
            if any(p is not None for p in percentiles):
                fail(f"step_sla_results.json '{label}': percentiles must be null when valid_duration is 0")
        else:
            if any(p is None for p in percentiles):
                fail(f"step_sla_results.json '{label}': percentiles must be non-null when valid_duration is {valid}")
            elif not all(percentiles[i] <= percentiles[i + 1] for i in range(4)):
                monotonic_bad += 1
                fail(f"step_sla_results.json '{label}': percentiles not monotonic: {percentiles}")
        match = re.match(r"^\s*(\d+)", label)
        if not match:
            fail(f"step_sla_results.json '{label}': label is not numbered (expected 'NN ...')")
        else:
            label_prefixes.add(int(match.group(1)))
    labels = [r.get("label") for r in sla if isinstance(r, dict)]
    duplicates = [l for l, c in Counter(labels).items() if c and c > 1]
    if duplicates:
        fail(f"step_sla_results.json: duplicate labels {duplicates}")
    if not arithmetic_bad and not monotonic_bad and not duplicates:
        ok(f"step_sla_results.json: {len(sla)} interval rows pass arithmetic and percentile rules")
    return label_prefixes


def check_case_file(rows, filename, required_keys):
    hashes = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            fail(f"{filename} row {index}: not an object")
            continue
        case_hash = row.get("case_hash")
        if not isinstance(case_hash, str) or not HASH_RE.match(case_hash):
            fail(f"{filename} row {index}: case_hash missing or not 64 lowercase-hex chars")
            continue
        hashes.append(case_hash)
        for key in required_keys:
            if key not in row:
                fail(f"{filename} row {index}: missing key '{key}'")
    duplicates = [h for h, c in Counter(hashes).items() if c > 1]
    if duplicates:
        fail(f"{filename}: {len(duplicates)} duplicate case_hash values")
    return set(hashes)


def check_promise_results(parsed, promise_cases):
    results = parsed.get("promise_outcomes_results.json")
    if not isinstance(results, dict) or "promise_outcomes" not in results:
        fail("promise_outcomes_results.json: missing the 'promise_outcomes' map")
        return None
    outcomes = results["promise_outcomes"]
    if not isinstance(outcomes, dict) or not outcomes:
        fail("promise_outcomes_results.json: 'promise_outcomes' must be a non-empty map")
        return results
    counter = Counter(
        r.get("promise_outcome")
        for r in promise_cases or []
        if isinstance(r, dict) and isinstance(r.get("promise_outcome"), str) and r.get("promise_outcome")
    )
    mismatched = []
    for name, count in counter.items():
        if name not in outcomes:
            mismatched.append(f"'{name}' missing from results map")
        elif norm(outcomes[name]) != count:
            mismatched.append(f"'{name}': results {outcomes[name]} vs per-case {count}")
    for name, value in outcomes.items():
        if norm(value) != 0 and name not in counter:
            mismatched.append(f"'{name}' in results map but absent from per-case rows")
    if mismatched:
        for item in mismatched:
            fail(f"promise outcome disagreement: {item}")
    else:
        ok(f"promise outcomes agree across results and per-case files ({sum(counter.values())} classified)")
    raw = json.dumps(results).lower()
    if "settlement" not in raw:
        warn("promise_outcomes_results.json: no settlement-unverified note found")
    arms = {k: v for k, v in results.items() if "arm_intervals" in k and isinstance(v, dict)}
    if not arms:
        warn("promise_outcomes_results.json: no compensation-arm interval aggregates (<arm>_arm_intervals_seconds)")
    return results


def build_result_timings(parsed, promise_results):
    """(p50, p95, n) triples and (p50, n) pairs that the results files justify."""
    triples, pairs = set(), set()
    sla = parsed.get("step_sla_results.json")
    if isinstance(sla, list):
        for row in sla:
            if not isinstance(row, dict):
                continue
            p50, p95 = to_num(row.get("p50_s")), to_num(row.get("p95_s"))
            valid = to_num(row.get("valid_duration"))
            if p50 is not None and valid:
                pairs.add((norm(p50), int(valid)))
                if p95 is not None:
                    triples.add((norm(p50), norm(p95), int(valid)))
    if isinstance(promise_results, dict):
        for key, value in promise_results.items():
            if "arm_intervals" not in key or not isinstance(value, dict):
                continue
            for interval in value.values():
                if not isinstance(interval, dict) or interval.get("p50") is None:
                    continue
                p50, p95, n = norm(interval.get("p50")), norm(interval.get("p95")), norm(interval.get("n"))
                if p50 is not None and n:
                    pairs.add((p50, int(n)))
                    if p95 is not None:
                        triples.add((p50, p95, int(n)))
    return triples, pairs


def check_draft(out, parsed, doc_name, result_triples):
    draft_name = doc_name[:-len("_Journey.md")].lower() + "_draft.json"
    draft_path = out / draft_name
    if not draft_path.is_file():
        fail(f"draft JSON missing: expected {draft_name} to accompany {doc_name}")
        return None
    draft = parsed.get(draft_name)
    if not isinstance(draft, dict):
        fail(f"{draft_name}: must be a JSON object")
        return None
    for key in ("id", "version", "activate", "approval", "scope", "warehouse_bindings",
                "production_bindings", "states", "correlation", "sla", "safety",
                "guardrails", "promise"):
        if key not in draft:
            fail(f"{draft_name}: missing key '{key}'")
    if draft.get("activate") is not False:
        fail(f"{draft_name}: activate must be false")
    if draft.get("approval") is not None:
        fail(f"{draft_name}: approval must be null until Journey Manager sign-off")
    bindings = draft.get("production_bindings")
    if not isinstance(bindings, dict) or not bindings:
        fail(f"{draft_name}: production_bindings must be a non-empty object")
    else:
        filled = [k for k, v in bindings.items() if v is not None]
        if filled:
            fail(f"{draft_name}: production_bindings must all stay null until verified: {filled}")
        else:
            ok(f"{draft_name}: {len(bindings)} production bindings all null (inactive scaffold)")
    scope = draft.get("scope")
    if not isinstance(scope, dict):
        fail(f"{draft_name}: scope must be an object")
    else:
        for key in ("project", "location", "product", "journey_key", "attempt_key"):
            value = scope.get(key)
            if not isinstance(value, str) or not value.strip():
                fail(f"{draft_name}: scope.{key} must be a non-empty string")
    warehouse = draft.get("warehouse_bindings")
    if not isinstance(warehouse, dict) or not warehouse:
        fail(f"{draft_name}: warehouse_bindings must be a non-empty object")
    promise = draft.get("promise")
    if not isinstance(promise, dict):
        fail(f"{draft_name}: promise must be an object")
    else:
        for key in ("definition", "breach_condition", "statistics_file", "per_case_file"):
            if key not in promise:
                fail(f"{draft_name}: promise missing '{key}'")
        if promise.get("closure_requires_settlement_evidence") is not True:
            fail(f"{draft_name}: promise.closure_requires_settlement_evidence must be true")
        if not any(isinstance(k, str) and re.match(r"^[a-z0-9_]+_arm$", k) for k in promise):
            fail(f"{draft_name}: promise must name each arm with a key ending '_arm'")
        monitoring = promise.get("monitoring_classes_zero_in_sample")
        if not isinstance(monitoring, list) or not monitoring:
            fail(f"{draft_name}: promise.monitoring_classes_zero_in_sample must list the at-risk/breach classes")
    states = draft.get("states")
    if not isinstance(states, list) or not states:
        fail(f"{draft_name}: states must be a non-empty array")
    else:
        bad_rows = bad_kinds = 0
        for state in states:
            if not isinstance(state, dict) or not {"id", "kind", "evidence"} <= set(state):
                bad_rows += 1
                continue
            if not kind_ok(state.get("kind", "")):
                bad_kinds += 1
                fail(f"{draft_name}: state '{state.get('id')}': unknown kind '{state.get('kind')}'")
        if bad_rows:
            fail(f"{draft_name}: {bad_rows} malformed state rows")
        kinds = {s.get("kind") for s in states if isinstance(s, dict)}
        if "start" not in kinds:
            fail(f"{draft_name}: states must contain the S1 'start' state")
        if not any(isinstance(k, str) and (k == "fulfilled" or k.startswith("fulfilled_via")) for k in kinds):
            fail(f"{draft_name}: states must contain a fulfilled promise-met state")
    correlations = draft.get("correlation")
    if not isinstance(correlations, list) or not correlations:
        fail(f"{draft_name}: correlation must be a non-empty array")
    else:
        for entry in correlations:
            if (not isinstance(entry, dict)
                    or not {"from", "to", "status"} <= set(entry)
                    or not all(isinstance(entry.get(k), str) and entry[k].strip() for k in ("from", "to", "status"))):
                fail(f"{draft_name}: malformed correlation entry: {entry}")
            elif not re.search(r"validated|candidate|unverified", entry["status"], re.IGNORECASE):
                warn(f"{draft_name}: correlation status should state its validation level: '{entry['status']}'")
    sla = draft.get("sla")
    if not isinstance(sla, dict):
        fail(f"{draft_name}: sla must be an object")
    else:
        if sla.get("status") != "not_approved":
            fail(f"{draft_name}: sla.status must be 'not_approved'")
        for key in ("customer_sla_seconds", "step_deadlines", "recovery_task_sla_seconds"):
            if sla.get(key) is not None:
                fail(f"{draft_name}: sla.{key} must be null until approved")
        percentiles = sla.get("percentiles")
        if not (isinstance(percentiles, list) and {50, 80, 90, 95, 99} <= set(percentiles)):
            fail(f"{draft_name}: sla.percentiles must include 50, 80, 90, 95, 99")
        end_to_end = sla.get("end_to_end")
        if not isinstance(end_to_end, dict) or not end_to_end:
            fail(f"{draft_name}: sla.end_to_end must carry at least one promise-arm end-to-end result")
        else:
            for arm, value in end_to_end.items():
                if not isinstance(value, dict) or not {"p50", "p95", "n"} <= set(value):
                    fail(f"{draft_name}: sla.end_to_end['{arm}'] must have p50/p95/n")
                    continue
                p50, p95, n = norm(value.get("p50")), norm(value.get("p95")), norm(value.get("n"))
                if n in (None, 0):
                    if p50 is not None or p95 is not None:
                        fail(f"{draft_name}: sla.end_to_end['{arm}'] has no valid pairs but non-null percentiles")
                    else:
                        warn(f"{draft_name}: sla.end_to_end['{arm}'] carries no observed figures - "
                             "fill p50/p95/n from the results files or explain the gap")
                    continue
                if None in (p50, p95):
                    fail(f"{draft_name}: sla.end_to_end['{arm}'] must report p50/p95 for n={n}")
                elif result_triples is not None and (p50, p95, int(n)) not in result_triples:
                    fail(
                        f"{draft_name}: sla.end_to_end['{arm}'] p50 {p50}s (p95 {p95}s, n={n}) "
                        "does not match the warehouse results"
                    )
        if result_triples and end_to_end:
            ok(f"{draft_name}: end_to_end figures match the warehouse results")
    safety = draft.get("safety")
    if not isinstance(safety, dict):
        fail(f"{draft_name}: safety must be an object")
    elif safety.get("execute_write_operations") is not False:
        fail(f"{draft_name}: safety.execute_write_operations must be false")
    guardrails = draft.get("guardrails")
    if not isinstance(guardrails, dict):
        fail(f"{draft_name}: guardrails must be an object")
    else:
        if guardrails.get("enforcement_status") != "proposed_not_deployed":
            fail(f"{draft_name}: guardrails.enforcement_status must be 'proposed_not_deployed'")
        for key in ("default_policy", "dangerous_gets", "restricted_operations"):
            if key not in guardrails:
                fail(f"{draft_name}: guardrails missing '{key}'")
        if not isinstance(guardrails.get("dangerous_gets"), list) or not guardrails.get("dangerous_gets"):
            fail(f"{draft_name}: guardrails.dangerous_gets must list the dangerous GETs")
        if not isinstance(guardrails.get("restricted_operations"), list) or not guardrails.get("restricted_operations"):
            fail(f"{draft_name}: guardrails.restricted_operations must list the restricted operations")
    for section in ("sla", "promise"):
        obj = draft.get(section)
        if not isinstance(obj, dict):
            continue
        for key, value in obj.items():
            if key.endswith("_file") and isinstance(value, str):
                if not (out / value).is_file():
                    fail(f"{draft_name}: {section}.{key} references missing file '{value}'")
    leftovers = sorted(set(PLACEHOLDER_RE.findall(draft_path.read_text())))
    if leftovers:
        fail(f"{draft_name}: unfilled template placeholders remain: {leftovers[:5]}")
    return draft


def check_document(out, parsed, timings, promise_results):
    docs = sorted(out.glob("*_Journey.md"))
    if len(docs) != 1:
        fail(f"expected exactly one *_Journey.md mapping document, found {len(docs)}: {[d.name for d in docs]}")
        return None
    doc = docs[0]
    text = doc.read_text()

    headings = re.findall(r"^## (\d)\. (.+?)\s*$", text, re.MULTILINE)
    numbers = [int(n) for n, _ in headings]
    if numbers != list(range(1, 8)):
        fail(f"{doc.name}: expected numbered sections 1..7 in order, found {numbers}")
    else:
        for number, title in headings:
            if not title.startswith(EXPECTED_SECTIONS[int(number)]):
                fail(f"{doc.name}: section {number} '{title}' should start with '{EXPECTED_SECTIONS[int(number)]}'")
        if numbers == list(range(1, 8)):
            ok(f"{doc.name}: all 7 required sections present in order")

    for phrase in ("review draft", "not production-ready", "Customer promise (disjunctive)",
                   "flowchart TD", "S1 is the start", "_draft.json"):
        if phrase.lower() not in text.lower():
            fail(f"{doc.name}: missing required phrase '{phrase}'")
    if text.count("Promise met") < 2:
        fail(f"{doc.name}: workflow graph must carry two promise-met terminal nodes with S1 end-to-end timings")
    if "p50" not in text:
        fail(f"{doc.name}: must report p50-based edge timings")
    if "-.->" not in text:
        warn(f"{doc.name}: no dashed breach edge in the workflow graph")
    if "console.cloud.google.com/bigquery" not in text:
        warn(f"{doc.name}: no BigQuery job links found in section 5")
    for name in ("step_sla_results.json", "all_case_timings.json", "promise_outcomes_results.json",
                 "candidate_classification.csv"):
        if name not in text:
            warn(f"{doc.name}: does not reference '{name}'")

    # No orphan evidence files: every results file shipped in the output dir must be
    # referenced from the document. Added after a v1 graph shipped while its
    # middle-layer evidence lived in an unreferenced results file
    # (see reference/middle-layer-discovery.md).
    for results_file in sorted(out.glob("*_results.json")):
        if results_file.name not in text:
            fail(f"{doc.name}: results file '{results_file.name}' exists in the output directory "
                 f"but is not referenced from the document (orphan evidence)")
    # Local artifact links must resolve so every claim stays auditable.
    for href in re.findall(r"\]\(([^)\s]+)\)", text):
        if re.fullmatch(r"[A-Za-z0-9._-]+\.(?:json|sql|csv|md)", href) and not (out / href).exists():
            warn(f"{doc.name}: links '{href}' but it does not exist in the output directory")

    count_match = re.search(r"each of ([\d,]+) scoped", text)
    if isinstance(timings, list) and timings:
        if not count_match:
            warn(f"{doc.name}: no 'one row for each of N scoped ...' statement found")
        elif int(count_match.group(1).replace(",", "")) != len(timings):
            fail(f"{doc.name}: says each of {count_match.group(1)} scoped journeys; "
                 f"all_case_timings.json has {len(timings)} rows")

    triples, pairs = build_result_timings(parsed, promise_results)
    doc_triples = {(norm(a), norm(b), int(c)) for a, b, c in TRIPLE_RE.findall(text)}
    doc_pairs = {(norm(a), int(b)) for a, b in PAIR_RE.findall(text)}
    if not doc_triples and not doc_pairs:
        fail(f"{doc.name}: no per-edge timings in 'p50 Xs (p95 Ys, n=Z)' format found")
    for triple in sorted(doc_triples):
        if triples and triple not in triples:
            fail(f"{doc.name}: edge timing p50 {triple[0]}s (p95 {triple[1]}s, n={triple[2]}) "
                 "not found in step_sla_results.json / promise_outcomes_results.json")
    for pair in sorted(doc_pairs):
        if pairs and pair not in pairs:
            fail(f"{doc.name}: edge timing p50 {pair[0]}s (n={pair[1]}) not found in the results files")
    if doc_triples or doc_pairs:
        ok(f"{doc.name}: {len(doc_triples)} p50+p95 and {len(doc_pairs)} p50-only edge timings all "
           "match the results files")

    leftovers = sorted(set(PLACEHOLDER_RE.findall(text)))
    if leftovers:
        fail(f"{doc.name}: unfilled template placeholders remain: {leftovers[:5]}")
    return doc.name


def main():
    parser = argparse.ArgumentParser(
        description="Validate product-journey-mapper outputs against the output contract."
    )
    parser.add_argument("output_dir", nargs="?", default=".",
                        help="journey artifact directory (default: current directory)")
    args = parser.parse_args()
    out = Path(args.output_dir).resolve()
    if not out.is_dir():
        print(f"FAIL  output directory does not exist: {out}")
        sys.exit(2)

    check_required_files(out)
    parsed = load_json_files(out)
    check_candidate_csv(out, parsed)
    label_prefixes = check_step_sla(parsed)

    timings = parsed.get("all_case_timings.json")
    promise_cases = parsed.get("promise_case_classification.json")
    timing_hashes = promise_hashes = None
    if not isinstance(timings, list) or not timings:
        fail("all_case_timings.json must be a non-empty array (one row per scoped journey)")
    else:
        timing_hashes = check_case_file(timings, "all_case_timings.json",
                                         ("outcome", "negative_order_interval_ids"))
    if not isinstance(promise_cases, list) or not promise_cases:
        fail("promise_case_classification.json must be a non-empty array")
    else:
        promise_hashes = check_case_file(promise_cases, "promise_case_classification.json", ("promise_outcome",))
    if timing_hashes is not None and promise_hashes is not None:
        if len(timings) != len(promise_cases):
            fail(f"per-case row counts differ: all_case_timings.json {len(timings)} vs "
                 f"promise_case_classification.json {len(promise_cases)}")
        if timing_hashes != promise_hashes:
            fail("case_hash sets differ between all_case_timings.json and promise_case_classification.json")
        else:
            ok(f"per-case files agree: {len(timing_hashes)} unique pseudonymous journeys in both")
    if isinstance(timings, list):
        for row in timings:
            if not isinstance(row, dict):
                continue
            for item in row.get("negative_order_interval_ids") or []:
                match = re.match(r"^\s*(\d+)", str(item))
                if not match:
                    warn(f"all_case_timings.json: unrecognized negative_order_interval_ids entry {item!r}")
                elif label_prefixes and int(match.group(1)) not in label_prefixes:
                    fail(f"all_case_timings.json: negative_order_interval_ids prefix "
                         f"'{str(item).strip()}' matches no step_sla_results.json label")

    promise_results = check_promise_results(parsed, promise_cases)
    result_triples, _ = build_result_timings(parsed, promise_results)

    doc_name = check_document(out, parsed, timings if isinstance(timings, list) else None, promise_results)
    if doc_name:
        check_draft(out, parsed, doc_name, result_triples)

    print("=" * 72)
    for msg in PASSES:
        print(f"PASS  {msg}")
    for msg in WARNS:
        print(f"WARN  {msg}")
    for msg in FAILS:
        print(f"FAIL  {msg}")
    print("=" * 72)
    print(f"{len(PASSES)} passed, {len(WARNS)} warnings, {len(FAILS)} failed")
    if FAILS:
        print("VALIDATION FAILED - fix every failure and re-run.")
        sys.exit(1)
    print("VALIDATION PASSED")
    sys.exit(0)


if __name__ == "__main__":
    main()
