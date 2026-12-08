"""Review the published Mapper export and evaluate elapsed-time deadlines."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re

BREACH = "SLA Breached"
RISK = "SLA Breach Risk"
TRACK = "On Track"
ASSESSMENT_POLICY = "escalation_forecast.v1"
OWNERS = {"Doer Agent", "Doer + Human Ticket", "Human Ticket"}


def instant(value):
    if not isinstance(value, str):
        raise ValueError("expected a timestamp with timezone")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("expected a timestamp with timezone")
    return result.astimezone(timezone.utc)


def stamp(value):
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


def name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", value):
        raise ValueError("expected an identifier")
    return value


def seconds(value, minimum=1):
    if type(value) is not int or not minimum <= value <= 315360000:
        raise ValueError("invalid duration in seconds")
    return value


@dataclass(frozen=True)
class Rule:
    id: str
    kind: str
    start: str
    end: str
    sla_s: int
    p50_s: int | None
    risk_window_s: int
    next_deadline_s: int | None
    owner: str

    @classmethod
    def read(cls, data, kind, start, end, rule_id):
        p50 = data.get("p50_s")
        if p50 is not None:
            seconds(p50, minimum=0)
        duration = seconds(data.get("approved_sla_s", p50))
        risk = seconds(data["risk_window_s"], minimum=0)
        if risk > duration or data["owner"] not in OWNERS:
            raise ValueError("invalid risk window or outcome owner")
        return cls(name(rule_id), kind, name(start), name(end), duration, p50,
                   risk, seconds(data["next_deadline_s"]) if kind == "escalation" else None,
                   data["owner"])


class Policy:
    def __init__(self, data):
        if data.get("activate") is not True or not data.get("approval", {}).get("reviewer"):
            raise ValueError("an active version with reviewer approval is required")
        self.approval = {"reviewer": data["approval"]["reviewer"],
                         "approved_at": stamp(instant(data["approval"]["approved_at"]))}
        self.journey = name(data["journey_name"])
        self.version = name(data["version"])
        self.start = name(data["start_node"])
        self.start_node_api = name(data["start_node_api"]) if "start_node_api" in data else None
        self.goal = name(data["goal_node"])
        self.freshness = seconds(data["max_evidence_age_s"])
        if data.get("schema_version") not in (None, "owe.mapper-analyst.v1"):
            raise ValueError("unsupported Analyst policy schema version")
        self.closed_probes = {name(k): name(v) for k, v in data.get("closed_node_apis", {}).items()}
        self.probes = {}
        self.rules = []
        self.steps = {}
        self.slow_p50 = {}
        self.paths = {}
        self.remaining_p50 = {}
        # The Studio export orders milestones topologically. S1 comes from intake.
        seen = {self.start}
        ancestors = {self.start: set()}
        for node in data["node_info"]:
            target, source = node["node_id"], node["from_node"]
            if source not in seen or target in seen:
                raise ValueError("node_info requires unique nodes in path order")
            seen.add(target)
            ancestors[target] = ancestors[source] | {source}
            self.probes[target] = name(node["node_api"])
            step = Rule.read(node, "node", source, target, target)
            self.steps[target] = step
            self.rules.append(step)
            slow = node.get("pending_after_p50_s")
            if slow is not None:
                if step.p50_s is None or seconds(slow, minimum=0) < step.p50_s:
                    raise ValueError("slow-cohort median requires a consistent step P50")
                self.slow_p50[target] = slow
        if self.closed_probes.keys() & seen:
            raise ValueError("closed nodes must be separate from monitored milestones")
        if self.goal not in self.probes:
            raise ValueError("missing goal probe")
        for span in data["escalation_nodes"]:
            start, end = span["from_node"], span["to_node"]
            if end not in self.probes or start not in ancestors[end]:
                raise ValueError("escalation must span forward milestones on the same path")
            rule = Rule.read(span, "escalation", start, end, span["id"])
            self.rules.append(rule)
            path = []
            node = end
            while node != start:
                path.append(self.steps[node])
                node = self.steps[node].start
            self.paths[rule.id] = list(reversed(path))
            remaining = span.get("remaining_p50_s", {})
            if not isinstance(remaining, dict) or remaining.keys() - {step.start for step in path}:
                raise ValueError("remaining P50 must belong to this escalation path")
            self.remaining_p50[rule.id] = {k: seconds(v, minimum=0) for k, v in remaining.items()}
        self.spans = [r for r in self.rules if r.kind == "escalation"]
        if not self.spans:
            raise ValueError("an approved escalation span is required to schedule checks")
        self.rules.append(Rule.read(data["customer_sla"], "customer", self.start,
                                    self.goal, "customer"))
        if len({r.id for r in self.rules}) != len(self.rules):
            raise ValueError("deadline IDs must be unique")

    def forecast(self, span, reached, skipped, now):
        """Estimate the checkpoint ETA from the latest evidenced step on its own path."""
        path = self.paths[span.id]
        index = max(i for i, step in enumerate(path) if step.start in reached)
        step = path[index]
        entered = reached[step.start]
        forecast = dict(from_node=step.start, pending_node=step.end, projected_at=None)
        remaining = path[index:]
        if any(r.end in skipped for r in remaining):
            return dict(forecast, basis="inapplicable_path")
        baseline = self.remaining_p50[span.id].get(step.start)
        if index == 0:
            baseline = span.p50_s if span.p50_s is not None else baseline
        basis = "measured_span_p50"
        if baseline is None and all(r.p50_s is not None for r in remaining):
            baseline = sum(r.p50_s for r in remaining)
            basis = "sum_of_step_p50s"
        if baseline is None or step.p50_s is None:
            return dict(forecast, basis="missing_timing_history")
        elapsed = (now - entered).total_seconds()
        dwell = max(elapsed, step.p50_s)
        if elapsed > step.p50_s and step.end in self.slow_p50:
            dwell = max(dwell, self.slow_p50[step.end])
        eta = max(now, entered + timedelta(seconds=baseline + dwell - step.p50_s))
        return dict(forecast, basis=basis, baseline_s=baseline, step_p50_s=step.p50_s,
                    elapsed_s=elapsed, estimated_step_s=dwell, projected_at=stamp(eta))

    def evaluate(self, reached, skipped, now):
        """Only open escalation spans vote. Completed rules remain in the audit trail."""
        active, missed = [], []
        for rule in self.rules:
            anchor = reached.get(rule.start)
            if anchor is None or rule.end in skipped:
                continue
            end = reached.get(rule.end)
            if end is not None and end < anchor:
                raise ValueError("out-of-order milestone evidence")
            if rule.kind == "node" or (rule.kind == "customer" and end is None):
                continue
            deadline = anchor + timedelta(seconds=rule.sla_s)
            if end is not None:
                if end > deadline:
                    missed.append(rule.id)
                continue
            if rule.kind != "escalation" or self.goal in reached:
                continue
            forecast = self.forecast(rule, reached, skipped, now)
            eta = forecast["projected_at"]
            if now >= deadline:
                label = BREACH
            elif eta is None:
                label = None
            else:
                label = RISK if instant(eta) > deadline else TRACK
            active.append(dict(rule_id=rule.id, kind=rule.kind, from_node=rule.start,
                               to_node=rule.end, owner=rule.owner, label=label,
                               anchor_at=stamp(anchor), due_at=stamp(deadline), forecast=forecast,
                               risk_at=stamp(deadline - timedelta(seconds=rule.risk_window_s)),
                               p50_s=rule.p50_s, approved_sla_s=rule.sla_s,
                               next_deadline_s=rule.next_deadline_s))
        priority = (BREACH, RISK, None, TRACK)
        active.sort(key=lambda item: (priority.index(item["label"]), item["due_at"], item["rule_id"]))
        label = active[0]["label"] if active else TRACK
        return label, active, missed

    def next_check(self, reached, skipped, now):
        """Choose a wake-up exclusively from the published escalation spans."""
        if self.goal in reached:
            return None
        candidates = []
        for span in self.spans:
            if span.start not in reached or span.end in reached or span.end in skipped:
                continue
            due = reached[span.start] + timedelta(seconds=span.sla_s)
            risk = due - timedelta(seconds=span.risk_window_s)
            if now < risk:
                at, reason = risk, "risk_window" if risk != due else "deadline"
            elif now < due:
                at, reason = due, "deadline"
            else:
                at, reason = now + timedelta(seconds=span.next_deadline_s), "breach_recheck"
            candidates.append((at, span.id, span.end, reason))
        if not candidates:
            # Keep the last reached escalation responsible for follow-through to
            # the goal. Before the first anchor, use the first published span.
            completed = [s for s in self.spans if s.end in reached]
            span = (max(completed, key=lambda s: reached[s.end]) if completed else
                    next((s for s in self.spans if s.end not in skipped), self.spans[0]))
            reason = "awaiting_final_node" if completed else "awaiting_anchor"
            candidates.append((now + timedelta(seconds=span.next_deadline_s),
                               span.id, span.end, reason))
        at, span_id, node_id, reason = min(candidates)
        return dict(at=stamp(at), escalation_node_id=span_id, node_id=node_id, reason=reason)
