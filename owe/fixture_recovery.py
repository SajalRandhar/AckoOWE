"""Resolve approved granular-node requests for the in-process demo operations adapter."""
import json
from hashlib import sha256
from pathlib import Path

API = json.loads((Path(__file__).parent / 'skills/doer/recovery_api.json').read_text())


def supports(node):
    curl = node.get('recovery_curl') or {}
    action = API['actions'].get(node['id'])
    return bool(action and curl.get('value') and curl.get('method') == API['method']
                and curl.get('path') == API['path'] and curl.get('source') == API['source']
                and curl.get('topic') == action['topic']
                and (node.get('guardrail') or {}).get('action') == 'resend:' + action['topic'])


def proposed(node):
    if supports(node):
        return dict(adapter=API['id'], inputs={k: {'source': field['sources'][0]}
                                               for k, field in API['fields'].items()})
    return None


def validate(node, config):
    if not supports(node) or not isinstance(config, dict) or set(config) != {'adapter', 'inputs'}:
        raise ValueError('Choose a mapped node with a registered demo recovery API.')
    fields = config['inputs']
    if config['adapter'] != API['id'] or not isinstance(fields, dict) or fields.keys() != API['fields'].keys():
        raise ValueError('The demo republish API requires order_id and topic.')
    for name, field in API['fields'].items():
        binding = fields[name]
        if not isinstance(binding, dict) or binding.get('source') not in field['sources']:
            raise ValueError(f'Unsupported binding for {name}.')
        if binding['source'] == 'constant':
            if set(binding) != {'source', 'value'} or binding['value'] != node['recovery_curl']['topic']:
                raise ValueError('The constant must match the mapped recovery topic for this node.')
        elif set(binding) != {'source'}:
            raise ValueError(f'Unexpected binding fields for {name}.')


def resolve(node, config, *, order_id, evidence_order, key, operator):
    """Construct the exact simulated request and report unresolved fields, without dispatch."""
    validate(node, config)
    if not isinstance(operator, dict) or any(name not in config['inputs'] or
            config['inputs'][name]['source'] != 'operator' for name in operator):
        raise ValueError('Supply only the fields configured for operator input.')
    expected = {'order_id': order_id, 'topic': node['recovery_curl']['topic']}
    sources = {'case.order_id': order_id, 'evidence.order_id': evidence_order, 'node.topic': expected['topic']}
    values, missing = {}, {}
    for name, binding in config['inputs'].items():
        source = binding['source']
        if source == 'operator':
            value = operator.get(name)
        elif source == 'constant':
            value = binding['value']
        else:
            value = sources[source]
        if value is None or value == '':
            missing[name] = f'Missing value from {source}'
        elif not isinstance(value, str) or value != expected[name]:
            missing[name] = 'Value does not match this case and its approved node action'
        else:
            values[name] = value
    return dict(adapter=API['id'], mode='fixture', method=API['method'],
                path=API['path'].replace('{order_id}', values.get('order_id', '{order_id}')),
                path_params={k: values[k] for k in ('order_id',) if k in values},
                body={k: values[k] for k in ('topic',) if k in values},
                headers={'Authorization': '[demo placeholder]', 'Idempotency-Key': key},
                missing=missing, operator_fields=[k for k, b in config['inputs'].items() if b['source'] == 'operator'])


def request_key(assignment):
    identity = [assignment[k] for k in ('case_id', 'policy_version', 'recovery_node_id', 'recovery_action_id', 'id')]
    return 'demo-' + sha256(json.dumps(identity).encode()).hexdigest()[:32]
