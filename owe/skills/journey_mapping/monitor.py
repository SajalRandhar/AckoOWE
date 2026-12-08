"""Compile the synthetic service's measured success path for Analyst policy review."""
from collections import defaultdict
from statistics import median


def success_path(draft):
    """Only propose a path if the graph has one unambiguous route to success."""
    parents = defaultdict(list)
    for edge in draft['edges']:
        parents[edge['to']].append(edge['from'])
    starts = [s['id'] for s in draft['states'] if s['kind'] == 'start']
    path = [s['id'] for s in draft['states'] if s['kind'] == 'success']
    if len(starts) != 1 or len(path) != 1:
        return []
    while path[-1] != starts[0]:
        incoming = parents[path[-1]]
        if len(incoming) != 1 or incoming[0] in path:
            return []
        path.append(incoming[0])
    return list(reversed(path))


def measure_spans(draft, events):
    path = success_path(draft)
    sources = {s['id']: s['source']['name'] for s in draft['states'] if s['id'] in path}
    times = defaultdict(dict)
    for event in events:
        if event.name in sources and event.source == sources[event.name]:
            times[event.order_id].setdefault(event.name, event.t)
    measured, slow_steps = {}, {}
    for i, start in enumerate(path):
        measured[start] = {}
        for end in path[i + 1:]:
            durations = [row[end] - row[start] for row in times.values()
                         if start in row and end in row and row[end] >= row[start]]
            if durations:
                typical = median(durations)
                measured[start][end] = round(typical * 60)
                if end == path[i + 1]:
                    slower = [d for d in durations if d > typical]
                    if slower:
                        slow_steps[end] = round(median(slower) * 60)
    return measured, slow_steps


def fixture_proposal(draft):
    """Units in the handoff are seconds. Targets on Studio states are outbound dwell."""
    path = success_path(draft)
    measured = draft.get('monitor_span_p50_s', {})
    if len(path) < 2 or path[-1] not in measured.get(path[0], {}):
        return None
    states = {s['id']: s for s in draft['states']}
    nodes, spans = [], []
    anchor = path[0]
    for source, target in zip(path, path[1:]):
        state = states[source]
        if not state.get('sla_min'):
            return None
        sla = max(1, round(state['sla_min'] * 60))
        owner = 'Doer Agent' if states[target].get('recovery_automation') == 'ai_agent' else 'Human Ticket'
        rule = dict(owner=owner, approved_sla_s=sla, risk_window_s=sla // 5)
        nodes.append(dict(node_id=target, from_node=source, node_api=target,
                          p50_s=measured.get(source, {}).get(target), **rule))
        slow = draft.get('monitor_slow_step_s', {}).get(target)
        if slow is not None:
            nodes[-1]['pending_after_p50_s'] = slow
        if states[target].get('escalation_node'):
            p50 = measured.get(anchor, {}).get(target)
            if p50 is None:
                return None
            duration = max(1, p50)
            retry = states[target].get('next_best_sla')
            spans.append(dict(id='span.' + target, from_node=anchor, to_node=target,
                              p50_s=p50, approved_sla_s=duration, risk_window_s=duration // 5,
                              next_deadline_s=max(1, round(retry * 60)) if retry else duration, owner=owner))
            spans[-1]['remaining_p50_s'] = {
                node: measured[node][target] for node in path[path.index(anchor) + 1:path.index(target)]
                if target in measured.get(node, {})}
            anchor = target
    if not spans:
        return None
    total = max(1, measured[path[0]][path[-1]])
    return dict(start_node=path[0], start_node_api=path[0], goal_node=path[-1],
                max_evidence_age_s=60, node_info=nodes, escalation_nodes=spans,
                closed_node_apis={s['id']: s['id'] for s in draft['states'] if s['kind'] == 'closed'},
                customer_sla=dict(p50_s=measured[path[0]][path[-1]], approved_sla_s=total,
                                  risk_window_s=total // 5, owner=nodes[-1]['owner']))
