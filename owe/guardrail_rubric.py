"""Guardrail rubric: which recovery tier each journey node may use.

Tiers, least to most human control:
  autonomous  the Doer acts on its own (re-sends one idempotent internal command)
  assisted    the Doer drafts, a person signs off before anything happens
  restricted  a person does the work; the Doer only assigns and reminds

The Journey Mapping Agent recommends a tier from code evidence. The rubric sets a *floor*:
a Journey Manager may make a node stricter, never looser. The engine and the Publisher both
enforce it, so an edit through the API cannot bypass the UI.
"""
from __future__ import annotations

import re

TIERS = ('autonomous', 'assisted', 'restricted')
RANK = {t: i for i, t in enumerate(TIERS)}

# One entry per rule. `floor` is the least human tier the rule allows.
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
    floor = (g or {}).get('floor') or 'restricted'
    return [t for t in TIERS if RANK[t] >= RANK[floor]]


def check(tier: str, g: dict) -> str | None:
    """Error text when `tier` is looser than the node's floor."""
    floor = (g or {}).get('floor')
    if not floor or RANK.get(tier, -1) >= RANK[floor]:
        return None
    rules = [RULES[i]['title'] for i in (g.get('rubric') or []) if RANK[RULES[i]['floor']] > RANK.get(tier, -1)]
    return (f'{tier.title()} is not allowed here: the guardrail rubric requires at least {floor.title()} '
            f'({", ".join(rules) or "rubric"}).')


def catalogue() -> dict:
    return dict(tiers=[dict(id='autonomous', title='Autonomous', who='Doer acts alone',
                            when='Only an idempotent, internal, non-financial command (e.g. re-send an issuance request).'),
                       dict(id='assisted', title='Assisted', who='Doer drafts · a person signs',
                            when='Customer-facing actions such as messages or document re-sends.'),
                       dict(id='restricted', title='Restricted', who='Person only',
                            when='Money, refunds, KYC, claims, cancellations, provider reconciliation, exceptions, or anything unproven.')],
                rules=[dict(id=k, **v) for k, v in RULES.items()])
