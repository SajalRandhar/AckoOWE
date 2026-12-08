"""Run from the repository root with python3 -m analyst_agent.monitor."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path

from . import store
from .policy import BREACH, RISK, Policy, instant, stamp
from .probes import NodeAPIs, ProbeError, case_ref, check_probe, observation


def read_json(path):
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)


def assess(db, policy, instance, probe, clock, *, expected_generation=None):
    ref = case_ref(instance["case_ref"])
    start = instant(instance["started_at"])
    prior = store.read_run(db, policy.journey, ref)
    if prior and (prior["version"] != policy.version or prior["started_at"] != stamp(start)):
        raise ValueError("instance is pinned to another start time or policy version")
    if expected_generation is not None and expected_generation != (prior["generation"] if prior else 0):
        raise store.ConcurrentAssessment("case already checked by another worker")
    previous = json.loads(prior["latest"]) if prior else {}
    if previous.get("state") in ("fulfilled", "fulfilled_late", "closed"):
        return previous
    now = clock()
    if start > now or (prior and instant(prior["checked_at"]) > now):
        raise ValueError("assessment precedes S1 or the last stored check")
    milestones = previous.get("milestones", {}).copy()
    milestones[policy.start] = stamp(start)
    evidence, gaps, skipped = {}, {}, set()
    # Authoritative terminal proof closes a run even if intermediate events are missing.
    probes = {**policy.closed_probes, **policy.probes}
    nodes = [policy.goal, *policy.closed_probes, *(n for n in policy.probes if n != policy.goal)]
    for node in nodes:
        key = probes[node]
        try:
            raw = probe(key, ref)
            item = observation(raw, node, ref, start, clock(), policy.freshness)
            if node in milestones and item["reached_at"] != milestones[node]:
                raise ProbeError("conflicting milestone history")
            evidence[node] = {**item, "node_api": key}
            if item["state"] == "reached":
                milestones[node] = item["reached_at"]
                if node == policy.goal or node in policy.closed_probes:
                    break
            elif item["state"] == "not_applicable":
                if node == policy.goal:
                    raise ProbeError("goal applicability unresolved")
                skipped.add(node)
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            gaps[node] = str(exc) if isinstance(exc, ProbeError) else "missing or invalid observation"

    now = clock()
    # Check all observations again at the decision time after network I/O.
    for node, item in evidence.items():
        if (now - instant(item["observed_at"])).total_seconds() > policy.freshness:
            gaps[node] = "evidence expired during assessment"
    label, deadlines, missed = None, [], []
    state = "monitoring"
    closed = bool(policy.closed_probes.keys() & milestones.keys()) and policy.goal not in milestones
    if not gaps and not closed:
        try:
            label, deadlines, missed = policy.evaluate(
                {key: instant(val) for key, val in milestones.items()}, skipped, now)
        except ValueError:
            gaps["ordering"] = "conflicting milestone order"
    if gaps:
        label, state = None, "evidence_gap"
        skipped = set(previous.get("skipped_nodes", []))
        # Preserve the last consistent set for follow-up on a conflicting read.
        milestones = previous.get("milestones", {policy.start: stamp(start)})
    elif closed:
        state = "closed"
    elif policy.goal in milestones:
        label = None
        state = "fulfilled_late" if "customer" in missed else "fulfilled"
    schedule = None if state == "closed" else policy.next_check({key: instant(val) for key, val in milestones.items()}, skipped, now)
    trigger = deadlines[0] if label in (RISK, BREACH) else None
    result = dict(schema_version="analyst.monitor.v1", journey_name=policy.journey,
                  version=policy.version, approval=policy.approval, case_ref=ref, started_at=stamp(start),
                  checked_at=stamp(now), classified_at=stamp(now) if label else None,
                  classification=label, state=state, deadlines=deadlines,
                  node_id=trigger["to_node"] if trigger else None,
                  trigger_rule_id=trigger["rule_id"] if trigger else None,
                  evidence=evidence, milestones=milestones, evidence_gaps=gaps,
                  completed_late_rules=missed, skipped_nodes=sorted(skipped), next_check=schedule,
                  next_check_at=schedule["at"] if schedule else None)
    return store.save(db, result, prior)


def process_cases(db, policy, cases, probe, clock, *, new_only=False):
    failed = False
    for item in cases:
        try:
            expected = item["generation"] if "generation" in item.keys() else None
            if new_only:
                ref = case_ref(item["case_ref"])
                existing = store.read_run(db, policy.journey, ref)
                if existing:
                    if (existing["version"] != policy.version or
                            existing["started_at"] != stamp(instant(item["started_at"]))):
                        raise ValueError("intake conflicts with a pinned instance")
                    continue
                expected = 0
            result = assess(db, policy, item, probe, clock, expected_generation=expected)
            print(json.dumps(result), flush=True)
        except store.ConcurrentAssessment:
            continue
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            failed = True
            print(f"Instance rejected: {exc}", file=sys.stderr, flush=True)
    return failed


def intake(path):
    cases = read_json(path)
    if not isinstance(cases, list):
        raise ValueError("expected a list of S1 instances")
    return cases


def discover(db, policy, probe, clock, read_page):
    key = (policy.journey, policy.version)
    with db:
        db.execute("INSERT OR IGNORE INTO intake_cursor VALUES(?,?,NULL)", key)
    cursor = db.execute("SELECT cursor FROM intake_cursor WHERE journey=? AND version=?", key).fetchone()[0]
    page = read_page(policy, cursor)
    if not isinstance(page, dict) or any(page.get(k) != v for k, v in
            (("journey_name", policy.journey), ("version", policy.version), ("node_id", policy.start))):
        raise ValueError("start-node response does not match the approved journey")
    cases, after = page.get("cases"), page.get("next_cursor")
    if not isinstance(cases, list) or (after is not None and (not isinstance(after, str) or not after)):
        raise ValueError("invalid start-node page")
    if cases and (not after or after == cursor):
        raise ValueError("a nonempty start-node page requires an advancing cursor")
    if process_cases(db, policy, cases, probe, clock, new_only=True):
        return
    if after is not None and after != cursor:
        with db:
            db.execute("UPDATE intake_cursor SET cursor=? WHERE journey=? AND version=? AND cursor IS ?",
                       (after, *key, cursor))


def watch(db, policy, probe, clock, manifest, poll_seconds, read_page=None):
    """Follow a journey until shutdown, even when there are no cases yet."""
    seen_manifest = None
    while True:
        # A temporary intake error must not block checks for known cases.
        try:
            if read_page:
                discover(db, policy, probe, clock, read_page)
            if manifest:
                info = Path(manifest).stat()
                revision = (info.st_ino, info.st_mtime_ns, info.st_size)
                if revision != seen_manifest:
                    failed = process_cases(db, policy, intake(manifest), probe, clock, new_only=True)
                    if not failed:
                        seen_manifest = revision
        except (OSError, ValueError) as exc:
            print(f"Intake unavailable: {exc}", file=sys.stderr, flush=True)
        due = store.scheduled(db, policy, due_at=stamp(clock()))
        failed = process_cases(db, policy, due, probe, clock)
        upcoming = store.scheduled(db, policy)
        delay = poll_seconds
        if upcoming and not failed:
            delay = min(delay, max(0, (instant(upcoming["wake_at"]) - clock()).total_seconds()))
        time.sleep(delay)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="cmd", required=True)
    for command in ("assess", "recheck", "watch"):
        sub = cmds.add_parser(command)
        sub.add_argument("--db", required=True)
        sub.add_argument("--config", required=True)
        if command in ("assess", "watch"):
            sub.add_argument("--cases", required=command == "assess")
        if command == "watch":
            sub.add_argument("--poll-seconds", type=int, default=5,
                             help="maximum idle delay before checking for new intake")
        group = sub.add_mutually_exclusive_group(required=True)
        group.add_argument("--bindings")
        group.add_argument("--fixtures")
        sub.add_argument("--at", help="fixed fixture clock, ISO 8601 with timezone")
    for command in ("inbox", "ack"):
        sub = cmds.add_parser(command)
        sub.add_argument("--db", required=True)
        if command == "ack":
            sub.add_argument("--case-id", required=True)
            sub.add_argument("--revision", type=int, required=True)
    check = cmds.add_parser("check-probe", help="validate one approved case-status adapter with one GET")
    check.add_argument("--config", required=True)
    check.add_argument("--bindings", required=True)
    check.add_argument("--node", required=True)
    check.add_argument("--case", required=True, help="JSON object containing case_ref and started_at")
    args = parser.parse_args()
    if args.cmd == "check-probe":
        try:
            config = read_json(args.config)
            if config.get("fixture_only"):
                raise ProbeError("a live check requires an approved live policy")
            result = check_probe(Policy(config), read_json(args.bindings), args.node,
                                 read_json(args.case), lambda: datetime.now(timezone.utc))
        except (OSError, KeyError, TypeError, ValueError) as exc:
            parser.exit(1, f"Status check failed: {exc}\n")
        print(json.dumps(result))
        return 0
    if args.cmd in ("inbox", "ack"):
        db = store.connect(Path(args.db).resolve().as_uri() + "?mode=rw")
        if args.cmd == "ack":
            store.acknowledge(db, args.case_id, args.revision)
        else:
            for result in store.inbox(db):
                print(json.dumps(result))
        return 0
    config = read_json(args.config)
    policy = Policy(config)
    mode = "fixture" if args.fixtures else "live"
    if config.get("fixture_only") and mode == "live":
        parser.error("example policy requires --fixtures")
    if args.at and mode != "fixture":
        parser.error("--at requires --fixtures")
    if args.cmd == "watch" and (args.at or args.poll_seconds < 1):
        parser.error("watch needs an advancing clock and a positive polling interval")
    at = instant(args.at) if args.at else None
    def clock():
        return at or datetime.now(timezone.utc)

    bindings = None
    read_page = None
    if args.fixtures:
        def probe(key, ref):
            try:
                return read_json(args.fixtures)[ref][key]
            except (OSError, ValueError) as exc:
                raise ProbeError("fixture observation unavailable") from exc
    else:
        bindings = read_json(args.bindings)
        probe = NodeAPIs(policy, bindings)
        if policy.start_node_api:
            read_page = probe.starts
    digest = hashlib.sha256(json.dumps([config, bindings], sort_keys=True).encode()).hexdigest()
    db = store.connect(args.db, mode)
    store.pin(db, policy, digest)
    if args.cmd == "watch":
        try:
            watch(db, policy, probe, clock, args.cases, args.poll_seconds, read_page)
        except KeyboardInterrupt:
            pass
        finally:
            db.close()
        return 0
    cases = (intake(args.cases) if args.cmd == "assess"
             else store.scheduled(db, policy, due_at=stamp(clock())))
    return int(process_cases(db, policy, cases, probe, clock))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        sys.exit(str(exc))
