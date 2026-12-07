"""Review the published Mapper export and evaluate elapsed-time deadlines."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re

BREACH = "SLA Breached"
RISK = "SLA Breach Risk"
TRACK = "On Track"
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
    next_deadline_s: int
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
                   risk, seconds(data["next_deadline_s"]), data["owner"])


class Policy:
    def __init__(self, data):
        if data.get("activate") is not True or not data.get("approval", {}).get("reviewer"):
            raise ValueError("an active version with reviewer approval is required")
        self.approval = {"reviewer": data["approval"]["reviewer"],
                         "approved_at": stamp(instant(data["approval"]["approved_at"]))}
        self.journey = name(data["journey_name"])
        self.version = name(data["version"])
        self.start = name(data["start_node"])
        self.goal = name(data["goal_node"])
        self.freshness = seconds(data["max_evidence_age_s"])
        self.retry = seconds(data["probe_retry_s"])
        self.probes = {}
        self.rules = []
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
            self.rules.append(Rule.read(node, "node", source, target, target))
        if self.goal not in self.probes:
            raise ValueError("missing goal probe")
        for span in data["escalation_nodes"]:
            start, end = span["from_node"], span["to_node"]
            if end not in self.probes or start not in ancestors[end]:
                raise ValueError("escalation must span forward milestones on the same path")
            self.rules.append(Rule.read(span, "escalation", start, end, span["id"]))
        self.rules.append(Rule.read(data["customer_sla"], "customer", self.start,
                                    self.goal, "customer"))
        if len({r.id for r in self.rules}) != len(self.rules):
            raise ValueError("deadline IDs must be unique")

    def evaluate(self, reached, skipped, now):
        """Each active rule keeps its original milestone anchor across retries."""
        active, missed = [], []
        for rule in self.rules:
            anchor = reached.get(rule.start)
            if anchor is None or rule.end in skipped:
                continue
            deadline = anchor + timedelta(seconds=rule.sla_s)
            end = reached.get(rule.end)
            if end is not None and end < anchor:
                raise ValueError("out-of-order milestone evidence")
            if end is not None:
                if end > deadline:
                    missed.append(rule.id)
                continue
            if self.goal in reached:
                continue
            risk_at = deadline - timedelta(seconds=rule.risk_window_s)
            status = BREACH if now >= deadline else RISK if now >= risk_at else TRACK
            active.append(dict(rule_id=rule.id, kind=rule.kind, from_node=rule.start,
                               to_node=rule.end, owner=rule.owner, label=status,
                               anchor_at=stamp(anchor), due_at=stamp(deadline),
                               risk_at=stamp(risk_at), p50_s=rule.p50_s,
                               approved_sla_s=rule.sla_s, next_deadline_s=rule.next_deadline_s))
        active.sort(key=lambda item: ([BREACH, RISK, TRACK].index(item["label"]),
                                      item["due_at"], item["rule_id"]))
        if self.goal in reached:
            return TRACK, None, active, missed
        if not active:
            raise ValueError("no applicable deadline")
        wakeups = [instant(a[k]) for a in active for k in ("risk_at", "due_at")
                   if instant(a[k]) > now]
        for a in active:
            if a["label"] == BREACH:
                wakeups.append(now + timedelta(seconds=a["next_deadline_s"]))
        return active[0]["label"], stamp(min(wakeups)), active, missed
