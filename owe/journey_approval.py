"""Content-bound approval digests for journey drafts.

Approvals are receipts over configuration, never a tool grant. The publisher checks
the receipts again before its side effect.
"""
import hashlib
import json


NODE_FIELDS = ('id', 'node_id', 'journey_id', 'label', 'kind', 'sla_min', 'breach_threshold_min', 'sla_value', 'sla_unit',
               'sla_basis', 'sla_percentile', 'sla_percentiles', 'owner', 'recovery_owner', 'guardrail',
               'escalation_node', 'escalation_reason', 'next_best_sla',
               'recovery_automation', 'recovery_automation_basis', 'retry_safety',
               'verification_curl', 'recovery_curl', 'evidence_tiers',
               'clock_start', 'stop_condition', 'race_condition', 'emitters', 'source')


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), default=str).encode()).hexdigest()


def node_digest(node, sha):
    return digest({'sha': sha, **{key: node.get(key) for key in NODE_FIELDS},
                   **({'recovery_request': node['recovery_request']} if node.get('recovery_request') is not None else {})})


def journey_digest(draft):
    return digest({'sha': draft['sha'], 'intent': draft['intent'],
                   'nodes': {s['id']: node_digest(s, draft['sha']) for s in draft['states']},
                   'edges': draft['edges'],
                   **({'analyst_monitor': draft['analyst_monitor'], 'journey_id': draft['journey_id'],
                       'fixture_only': draft.get('monitor_fixture_only', True)}
                      if draft.get('analyst_monitor') is not None else {})})


def unapproved_nodes(draft):
    return [s['id'] for s in draft['states'] if not s.get('approval') or
            s['approval'].get('digest') != node_digest(s, draft['sha'])]
