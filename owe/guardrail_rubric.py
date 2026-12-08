"""Guardrail rubric: which recovery tier each journey node should keep a human in.

Tiers, least to most human control:
  autonomous  the Doer acts on its own (re-sends one idempotent internal command)
  assisted    the Doer drafts, a person signs off before anything happens
  restricted  a person does the work; the Doer only assigns and reminds

The Journey Mapping Agent recommends a tier from code evidence. The rubric sets a
*floor* — the tier the evidence justifies. Policy v2 (project owner, 8 December
2026): the floor is a recommendation, not a lock. A Journey Manager may pick any
tier, including one looser than the floor, but the platform records the override
on the node (`guardrail.override`) with the rubric rule that was overridden, and
the Publisher refuses a looser tier whose override is not recorded. The evidence
itself is never rewritten: a node with no idempotency guard still says so, whatever
tier the approver picked.
"""
from __future__ import annotations

import re

TIERS = ('autonomous', 'assisted', 'restricted')
RANK = {t: i for i, t in enumerate(TIERS)}

# One entry per rule. `floor` is the tier the evidence justifies; the approver may
# override it (recorded), and the `why` is shown in the override note and the UI.
RULES = {
    'money': dict(title='Money movement', floor='restricted',
                  why='Payments, refunds, payouts and settlements move money. A person must act.'),
    'high_stake': dict(title='High stake or regulated', floor='restricted',
                       why='KYC, claims, cancellations, underwriting and fraud decisions change what the customer is owed.'),
    'external': dict(title='External provider callback', floor='restricted',
                     why='The next step comes from a provider. A person reconciles with the provider.'),
    'exception': dict(title='Designed business exception', floor='restricted',
                      why='The service stops on purpose and needs a judgement call.'),
    'no_idempotency': dict(title='No idempotency guard', floor='restricted',
                           why='Re-running could repeat side effects. A person reviews first.'),
    'unverified': dict(title='Unverified action', floor='restricted',
                       why='No deployed code path or recovery action is proven yet.'),
    'customer': dict(title='Customer facing', floor='assisted',
                     why='Anything the customer sees (email, SMS, WhatsApp, call) needs a person to sign off.'),
    'idempotent': dict(title='Idempotent internal command', floor='autonomous',
                       why='Re-sending is safe and invisible to the customer, so the Doer may act alone.'),
    'terminal': dict(title='Terminal state', floor='restricted', why='No recovery action on a final state.'),
}

HIGH_STAKE = re.compile(r'refund|payout|settle|charge|debit|mandate|kyc|claim|cancel|underwrit|fraud|endorse|premium', re.I)
MONEY = re.compile(r'refund|payout|settle|charge|debit|mandate|gateway\.', re.I)
CUSTOMER = re.compile(r'comms\.|email|sms|whatsapp|notify_customer|push', re.I)


def stricter(a: str, b: str) -> str:
    return a if RANK.get(a, 2) >= RANK.get(b, 2) else b


def assess(guardrail: dict, extra_text: str = '') -> dict:
    """Return the guardrail with `floor`, `rubric` and a tier raised to the floor.

    `guardrail['rubric']` may already name the code-evidence rule; keyword checks on the recovery
    topic and handler calls add money / high-stake / customer-facing rules.
    """
    g = dict(guardrail or {})
    ids = list(dict.fromkeys(g.get('rubric') or []))
    text = ' '.join(filter(None, [g.get('topic') or '', g.get('action') or '', ' '.join(g.get('calls') or []), extra_text]))
    if MONEY.search(text) and 'money' not in ids:
        ids.append('money')
    elif HIGH_STAKE.search(text) and 'high_stake' not in ids and 'money' not in ids:
        ids.append('high_stake')
    if CUSTOMER.search(text) and 'customer' not in ids:
        ids.append('customer')
    if not ids:
        ids = ['unverified']
    floor = 'autonomous'
    for i in ids:
        floor = stricter(floor, RULES[i]['floor'])
    g['rubric'] = ids
    g['floor'] = floor
    rec = stricter(g.get('recommended') or g.get('tier') or 'restricted', floor)
    g['recommended'] = rec
    g['tier'] = stricter(g.get('tier') or rec, floor)
    return g


def allowed(g: dict) -> list[str]:
    """Tiers the code evidence justifies — the recommended range, not a lock."""
    floor = (g or {}).get('floor') or 'restricted'
    return [t for t in TIERS if RANK[t] >= RANK[floor]]


def override(tier: str, g: dict) -> dict | None:
    """The recorded human override when `tier` is looser than the evidence floor, else None.

    The dict travels on the node (`guardrail.override`) so the approval, the Publisher
    and the audit trail all see that a person chose below the code-evidence floor.
    """
    floor = (g or {}).get('floor')
    if not floor or RANK.get(tier, -1) >= RANK[floor]:
        return None
    rules = [RULES[i]['title'] for i in (g.get('rubric') or []) if RANK[RULES[i]['floor']] > RANK.get(tier, -1)]
    why = [RULES[i]['why'] for i in (g.get('rubric') or []) if RANK[RULES[i]['floor']] > RANK.get(tier, -1)]
    return dict(floor=floor, rubric=list(g.get('rubric') or []),
                note=(f'Journey Manager override: the code evidence ({", ".join(rules) or "rubric"}) '
                      f'recommends at least {floor.title()}'
                      + (f' — {" ".join(why)}' if why else '') + '.'))


def catalogue() -> dict:
    return dict(tiers=[dict(id='autonomous', title='Autonomous', who='Doer acts alone',
                            when='Only an idempotent, internal, non-financial command (e.g. re-send an issuance request).'),
                       dict(id='assisted', title='Assisted', who='Doer drafts · a person signs',
                            when='Customer-facing actions such as messages or document re-sends.'),
                       dict(id='restricted', title='Restricted', who='Person only',
                            when='Money, refunds, KYC, claims, cancellations, provider reconciliation, exceptions, or anything unproven.')],
                rules=[dict(id=k, **v) for k, v in RULES.items()])
