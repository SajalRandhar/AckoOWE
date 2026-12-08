"""Node property defaults: escalation, SLA basis, recovery automation.

Every default here is a *versioned policy*, not a judgement call in the moment.
The Journey Manager (human supervisor) can change any of them per node; the
engine records the change, resets that node's approval, and never lets a
default claim more trust than its evidence.

Why defaults matter: they keep the human out of the loop when the evidence is
clear, and make exactly one person (the supervisor finalising the journey)
accountable when it is not.
"""
from __future__ import annotations

import math

from owe.skills.journey_mapping import validity

# ---------------------------------------------------------------------------
# Escalation nodes — where the Analyst Agent re-fills state values.
#
# An escalation node is a point where being stuck decides customer satisfaction.
# The Analyst re-samples runs at these nodes on the node's SLA cadence, and on
# the next-best SLA once the primary one is breached. Default rule (v1):
#   * promise-met terminals  (kind == 'success')
#   * stranded-customer states (kind in exception/closed AND a recovery queue matched)
#   * money-touching steps    (an emitting handler calls the gateway/ledger/refund)
# Everything else defaults to No. The rule is advisory: the supervisor owns it.
# ---------------------------------------------------------------------------
ESCALATION_POLICY = dict(version=1, note='Escalation nodes set the Analyst re-check cadence.')

# Recovery queues by exception word, shared by the mapper and the migration backfill.
RECOVERY_QUEUES = [('blocked', 'Policy Operations'), ('bounced', 'Customer Experience'),
                   ('failed', 'Payments Operations')]

WRITE_METHODS = ('POST', 'PUT', 'PATCH', 'DELETE')

# Recovery automation policy v2: a write recovery defaults to a human; a
# read-only recovery defaults to the AI agent. The guardrail rubric floor is a
# recommendation, not a lock (owner decision, 8 December 2026): a Journey
# Manager may override it per node — including granting autonomy where code
# evidence shows no idempotency guard — and the platform records the override
# on the node and shows it at approval. The evidence itself never moves.
RECOVERY_AUTOMATION_POLICY = dict(
    version=2,
    write_default='human', read_default='ai_agent',
    note=('Policy v2: write recoveries default to human first. The Journey Manager may '
          'flip a node to the AI agent against the rubric recommendation; the override is '
          'recorded on the node (guardrail.override) and shown at approval. The code '
          'evidence (money, external, no idempotency) is never rewritten by the choice.'),
)


def pct(values: list[float], q: float):
    """Linear-interpolated percentile, matching the platform's timing math."""
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 2)


def percentiles(values: list[float]) -> dict:
    """The percentile menu the SLA selector offers, always with n."""
    return dict(p50=pct(values, .5), p60=pct(values, .6), p90=pct(values, .9),
                p95=pct(values, .95), n=len(values))


def recommend_escalation(kind: str, emitter_calls: list[str], recovery_queue: str | None) -> tuple[bool, str]:
    """Default escalation flag + the reason that shows in the properties panel."""
    if kind == 'success':
        return True, 'Promise-met terminal: where the customer promise is decided.'
    if kind in ('exception', 'closed') and recovery_queue:
        return True, f'Stranded-customer state: a person from {recovery_queue} must rescue it.'
    if any(c.startswith(('gateway.', 'ledger.', 'refund')) for c in emitter_calls):
        return True, 'Money-touching step: a customer who paid is waiting while it is stuck.'
    if kind == 'start':
        return False, 'Journey start; escalation begins when money moves or the promise is decided.'
    return False, 'Intermediate system step; the next escalation node covers the customer.'


def recommend_automation(recovery_curl: dict | None, guardrail: dict) -> tuple[str, str]:
    """Default recovery automation from the composed curl's method, floored by the rubric.

    Returns ('ai_agent' | 'human', basis). The rubric floor is the *default
    recommendation*: money, external callbacks, unverified actions and missing
    idempotency keep a human unless a Journey Manager overrides the node — the
    override is recorded on the node and shown at approval (policy v2).
    """
    g = guardrail or {}
    floor = g.get('floor') or 'restricted'
    if not recovery_curl:
        return 'human', 'No recovery action exists for the agent to run; a person recovers this node.'
    method = (recovery_curl.get('method') or 'GET').upper()
    if floor != 'autonomous':
        rules = ', '.join(g.get('rubric') or ['rubric'])
        return 'human', (f'Guardrail rubric ({rules}) recommends a person before any automated '
                         'recovery; a Journey Manager may override this per node and the override is recorded.')
    if method in WRITE_METHODS:
        return 'human', (f'Policy v2: the recovery call is a write ({method}); '
                         'a human runs it first. Flip to the AI agent per node once retry-safety is verified.')
    return 'ai_agent', f'Read-only recovery ({method}) on an idempotent, non-financial step; the agent may run it.'


def backfill_node(node: dict, journey_id: str | None = None) -> dict:
    """Give a draft saved before these properties existed their honest defaults.

    The backfill recomputes what the saved evidence still supports: the rubric
    records money movement, the kind decides terminals and stranded states.
    Handler call-graphs and composed cURLs are not in a saved draft, so a
    money-touching *step* keeps its rubric evidence and recovery automation
    falls back to a human — re-discovery at a pinned commit recomputes the rest.
    """
    node.setdefault('node_id', node.get('id'))
    node.setdefault('journey_id', journey_id)
    node.setdefault('sla_percentile', 'custom' if (node.get('sla_basis') or '').startswith('Journey Manager')
                    else 'p50')
    stats = node.get('stats') or {}
    node.setdefault('sla_percentiles', dict(p50=stats.get('p50'), p60=None, p90=None,
                                            p95=stats.get('p95'), n=stats.get('n', 0)))
    g = node.get('guardrail') or {}
    queue = next((q for w, q in RECOVERY_QUEUES if w in str(node.get('id') or '')), None)
    if node.get('kind') == 'success':
        escalation, reason = True, 'Promise-met terminal: where the customer promise is decided.'
    elif node.get('kind') in ('exception', 'closed') and queue:
        escalation, reason = True, f'Stranded-customer state: a person from {queue} must rescue it.'
    elif 'money' in (g.get('rubric') or []):
        escalation, reason = True, ('Money-touching step (guardrail rubric): a customer who paid '
                                    'is waiting while it is stuck.')
    else:
        escalation, reason = False, 'Migrated default; re-discovery recomputes the escalation rule.'
    node.setdefault('escalation_node', escalation)
    node.setdefault('escalation_reason', reason)
    node.setdefault('next_best_sla', node.get('sla_min') if escalation else None)
    node.setdefault('recovery_automation', 'human')
    node.setdefault('recovery_automation_basis',
                    'Migrated default: no composed recovery action is verified for the agent; a person recovers this node.')
    node.setdefault('recovery_automation_default', 'human')
    node.setdefault('retry_safety', dict(tier=g.get('tier'), floor=g.get('floor'), rubric=g.get('rubric'),
                                         safe_to_repeat=g.get('floor') == 'autonomous',
                                         summary='Backfilled from the guardrail rubric.'))
    node.setdefault('verification_curl', None)
    node.setdefault('recovery_curl', None)
    node.setdefault('validity', validity.assess(node))
    node.setdefault('evidence_tiers', dict(migration='backfilled defaults; re-discover at a pinned commit for full evidence'))
    return node
