from collections import Counter
from dataclasses import dataclass


@dataclass(frozen=True)
class Group:
    id: str
    label: str


@dataclass(frozen=True)
class Ticket:
    desk: str
    number: str
    issue_id: str
    date: str
    current: bool = True
    included: bool = True
    child: bool = False
    groups: tuple[Group, ...] = ()
    sample_case: str | None = None
    cluster_example_id: str | None = None

    @property
    def key(self) -> tuple[str, str]:
        return self.desk, self.number


@dataclass(frozen=True)
class Escalation:
    ticket_key: tuple[str, str]
    reported: bool
    status: str | None


def summarize_node(current: list[Ticket], previous: list[Ticket], reported: dict, path: list[str]) -> dict:
    linked = [reported[t.key] for t in current if t.key in reported]
    samples = sorted({t.sample_case for t in current if t.sample_case})
    node = {
        'path': path, 'level': len(path) + 1, 'tickets': len(current),
        'change': len(current) - len(previous), 'escalations': len(linked),
        'pending': sum(bool(e.status and e.status.strip().upper() not in {'CLOSED', 'RESOLVED'}) for e in linked),
        'sample_case_ids': samples, 'linked_tickets': sum(t.sample_case is not None for t in current),
        'children': [],
    }
    depth = len(path)
    if not any(len(t.groups) > depth for t in current):
        return node

    def group_by_next(tickets):
        grouped = {}
        for ticket in tickets:
            group = ticket.groups[depth] if len(ticket.groups) > depth else Group('unclassified', 'Unclassified')
            grouped.setdefault(group, []).append(ticket)
        return grouped

    prior_groups = group_by_next(previous)
    for group, members in sorted(group_by_next(current).items(), key=lambda item: (-len(item[1]), item[0].id)):
        child = summarize_node(members, prior_groups.get(group, []), reported, [*path, group.id])
        node['children'].append({'label': group.label, **child})
    return node


def find_node(issue: dict, path: list[str]) -> dict | None:
    node = issue
    for depth, segment in enumerate(path):
        node = next((child for child in node.get('children', []) if child['path'][depth] == segment), None)
        if node is None:
            return None
    return node


def summarize(issues: list[dict], tickets: list[Ticket], escalations: list[Escalation], lob: str) -> dict:
    issue_index = {issue['id']: issue for issue in issues if lob == 'All' or issue['lob'] == lob}
    eligible = {
        t.key: t for t in tickets if t.included and not t.child and t.issue_id in issue_index
    }
    current = {key: t for key, t in eligible.items() if t.current}
    reported = {e.ticket_key: e for e in escalations if e.reported and e.ticket_key in current}
    counts = Counter(t.issue_id for t in current.values())
    current_by_issue = {}
    previous_by_issue = {}
    for ticket in eligible.values():
        bucket = current_by_issue if ticket.current else previous_by_issue
        bucket.setdefault(ticket.issue_id, []).append(ticket)
    rows = []
    cumulative = 0
    for issue_id in sorted(counts, key=lambda i: (-counts[i], i)):
        cumulative += counts[issue_id]
        rows.append({
            **issue_index[issue_id],
            **summarize_node(current_by_issue[issue_id], previous_by_issue.get(issue_id, []), reported, []),
            'share': round(100 * counts[issue_id] / len(current), 1),
            'cumulative': round(100 * cumulative / len(current), 1),
        })
    return {'tickets': len(current), 'escalations': len(reported), 'pending': sum(row['pending'] for row in rows), 'issues': rows}
