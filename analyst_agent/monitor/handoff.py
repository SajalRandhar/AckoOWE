"""Versioned Journey Studio publication consumed by the SQLite monitor."""
from .policy import Policy

SCHEMA = 'owe.mapper-analyst.v1'
FIELDS = {'start_node', 'start_node_api', 'goal_node', 'max_evidence_age_s',
          'node_info', 'escalation_nodes', 'customer_sla', 'closed_node_apis'}


def compile_policy(draft, settings, version, reviewer, approved_at):
    if not isinstance(settings, dict) or settings.keys() - FIELDS:
        raise ValueError('Unexpected Analyst settings. Supply monitor rules and registered read API identifiers.')
    if not all(isinstance(settings.get(key), list) for key in ('node_info', 'escalation_nodes')):
        raise ValueError('node_info and escalation_nodes must be lists.')
    for node in settings['node_info']:
        if not isinstance(node, dict) or node.keys() - {'node_id', 'node_api', 'from_node', 'approved_sla_s',
                                                        'p50_s', 'risk_window_s', 'owner', 'pending_after_p50_s'}:
            raise ValueError('Invalid node rule fields.')
    timing = {'approved_sla_s', 'p50_s', 'risk_window_s', 'owner'}
    for span in settings['escalation_nodes']:
        if not isinstance(span, dict) or span.keys() - (timing | {'id', 'from_node', 'to_node', 'next_deadline_s', 'remaining_p50_s'}):
            raise ValueError('Invalid escalation rule fields.')
    customer = settings.get('customer_sla')
    if not isinstance(customer, dict) or customer.keys() - timing:
        raise ValueError('Invalid customer SLA fields.')
    config = dict(settings, schema_version=SCHEMA, journey_name=draft['journey_id'],
                  version=version, activate=True, fixture_only=draft.get('monitor_fixture_only', True),
                  approval=dict(reviewer=reviewer, approved_at=approved_at),
                  mapper_commit=draft['sha'])
    try:
        policy = Policy(config)
        states = {s['id']: s for s in draft['states']}
        apis = [*policy.probes.values(), *policy.closed_probes.values()]
        if len(apis) != len(set(apis)):
            raise ValueError('Each node needs a distinct read adapter identifier.')
        edges = {(e['from'], e['to']) for e in draft['edges']}
        if not policy.start_node_api or states[policy.start]['kind'] != 'start' or states[policy.goal]['kind'] != 'success':
            raise ValueError('An intake API, mapped start and mapped success node are required.')
        for rule in policy.rules:
            if rule.kind == 'node' and (rule.start, rule.end) not in edges:
                raise ValueError('Analyst node rule must follow a mapped transition.')
            if rule.kind == 'escalation' and not states[rule.end].get('escalation_node'):
                raise ValueError('Escalation checks must target a reviewed escalation node.')
        if any(states[node]['kind'] != 'closed' for node in policy.closed_probes):
            raise ValueError('Only mapped closed nodes can end monitoring without fulfilment.')
    except (TypeError, KeyError, AttributeError) as exc:
        raise ValueError(f'Invalid Analyst monitor settings: {exc}') from exc
    return config
