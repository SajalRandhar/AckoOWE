"""Content-bound approval digests for journey drafts.

Approvals are receipts over configuration, never a tool grant. The publisher checks
the receipts again before its side effect.
"""
import hashlib
import json


NODE_FIELDS = ('id', 'label', 'kind', 'sla_min', 'breach_threshold_min', 'sla_value', 'sla_unit',
               'sla_basis', 'owner', 'recovery_owner', 'guardrail', 'clock_start',
               'stop_condition', 'race_condition', 'emitters', 'source')


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), default=str).encode()).hexdigest()


def node_digest(node, sha):
    return digest({'sha': sha, **{key: node.get(key) for key in NODE_FIELDS}})


def journey_digest(draft):
    return digest({'sha': draft['sha'], 'intent': draft['intent'],
                   'nodes': {s['id']: node_digest(s, draft['sha']) for s in draft['states']},
                   'edges': draft['edges']})


def unapproved_nodes(draft):
    return [s['id'] for s in draft['states'] if not s.get('approval') or
            s['approval'].get('digest') != node_digest(s, draft['sha'])]
