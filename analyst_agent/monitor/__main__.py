"""Run from the repository root with python3 -m analyst_agent.monitor."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import sqlite3
import sys

from . import store
from .policy import Policy, instant, stamp
from .probes import NodeAPIs, ProbeError, case_ref, observation


def read_json(path):
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)


def assess(db, policy, instance, probe, clock):
    ref = case_ref(instance["case_ref"])
    start = instant(instance["started_at"])
    prior = store.read_run(db, policy.journey, ref)
    if prior and (prior["version"] != policy.version or prior["started_at"] != stamp(start)):
        raise ValueError("instance is pinned to another start time or policy version")
    previous = json.loads(prior["latest"]) if prior else {}
    if previous.get("state") in ("fulfilled", "fulfilled_late"):
        return previous
    now = clock()
    if start > now or (prior and instant(prior["checked_at"]) > now):
        raise ValueError("assessment precedes S1 or the last stored check")
    milestones = previous.get("milestones", {}).copy()
    milestones[policy.start] = stamp(start)
    evidence, gaps, skipped = {}, {}, set()
    # Authoritative terminal proof closes a run even if intermediate events are missing.
    nodes = [policy.goal] + [n for n in policy.probes if n != policy.goal]
    for node in nodes:
        key = policy.probes[node]
        try:
            raw = probe(key, ref)
            item = observation(raw, node, ref, start, clock(), policy.freshness)
            if node in milestones and item["reached_at"] != milestones[node]:
                raise ProbeError("conflicting milestone history")
            evidence[node] = {**item, "node_api": key}
            if item["state"] == "reached":
                milestones[node] = item["reached_at"]
                if node == policy.goal:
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
    if not gaps:
        try:
            label, next_check, deadlines, missed = policy.evaluate(
                {key: instant(val) for key, val in milestones.items()}, skipped, now)
        except ValueError:
            gaps["ordering"] = "conflicting milestone order"
    if gaps:
        label, state = None, "evidence_gap"
        next_check = stamp(now + timedelta(seconds=policy.retry))
        # Preserve the last consistent set for follow-up on a conflicting read.
        milestones = previous.get("milestones", {policy.start: stamp(start)})
    elif policy.goal in milestones:
        label = None
        state = "fulfilled_late" if "customer" in missed else "fulfilled"
    result = dict(schema_version="analyst.monitor.v1", journey_name=policy.journey,
                  version=policy.version, approval=policy.approval, case_ref=ref, started_at=stamp(start),
                  checked_at=stamp(now), classification=label, state=state, deadlines=deadlines,
                  evidence=evidence, milestones=milestones, evidence_gaps=gaps,
                  completed_late_rules=missed, next_check_at=next_check)
    return store.save(db, result, prior)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="cmd", required=True)
    for command in ("assess", "recheck"):
        sub = cmds.add_parser(command)
        sub.add_argument("--db", required=True)
        sub.add_argument("--config", required=True)
        if command == "assess":
            sub.add_argument("--cases", required=True)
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
    args = parser.parse_args()
    if args.cmd in ("inbox", "ack"):
        from pathlib import Path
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
    at = instant(args.at) if args.at else None
    def clock():
        return at or datetime.now(timezone.utc)

    bindings = None
    if args.fixtures:
        samples = read_json(args.fixtures)
        def probe(key, ref):
            return samples[ref][key]
    else:
        bindings = read_json(args.bindings)
        probe = NodeAPIs(policy, bindings)
    digest = hashlib.sha256(json.dumps([config, bindings], sort_keys=True).encode()).hexdigest()
    db = store.connect(args.db, mode)
    store.pin(db, policy, digest)
    if args.cmd == "assess":
        cases = read_json(args.cases)
        if not isinstance(cases, list):
            raise ValueError("expected a list of S1 instances")
    else:
        cases = db.execute("""SELECT case_ref, started_at FROM runs
                              WHERE journey=? AND version=? AND next_check_at<=?
                              ORDER BY next_check_at""",
                           (policy.journey, policy.version, stamp(clock()))).fetchall()
    failed = False
    for item in cases:
        try:
            result = assess(db, policy, item, probe, clock)
            print(json.dumps(result))
        except (ValueError, KeyError, TypeError) as exc:
            failed = True
            print(f"Instance rejected: {exc}", file=sys.stderr)
    return int(failed)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        sys.exit(str(exc))
