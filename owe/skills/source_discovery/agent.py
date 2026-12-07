"""Source Discovery: bind journey states to proving sources and plan cost-safe queries."""
from __future__ import annotations

import json
import re
from pathlib import Path

PACK = Path(__file__).resolve().parents[2] / 'context' / 'sources.json'
TRUST = ['system_of_record', 'event log', 'provider events', 'candidate', 'most trusted']
BLOCKED = re.compile(r'(content_data|rendered_body|communication_data|enriched_|metadata|pg_response|raw_pgresponse|card_details|'
                     r'^email$|^phone$|customer_name|customer_phone|account_number|ifsc|upi_id|payer_vpa|name_on_card|stage_text)')


class UnsafeQuery(ValueError):
    pass


def load_pack():
    return json.loads(PACK.read_text())


def trust_rank(src):
    t = (src.get('trust') or 'candidate').lower()
    if 'most trusted' in t:
        return 0
    return next((i + 1 for i, k in enumerate(TRUST) if k in t), 9)


def bindings(pack, state):
    c = [s for s in pack['sources'] if state in (s.get('owe_states') or {})]
    return sorted(c, key=lambda s: (trust_rank(s), 'lag' in json.dumps(s.get('freshness', ''))))


def plan_query(src, columns, where='', window_param='@window_start', max_gb=5):
    """Return a partition-pruned, PII-free SQL plan for a source in the pack."""
    part = (src.get('partition') or '').split(' ')[0]
    if not part:
        raise UnsafeQuery(f'{src["id"]}: partition column unknown — read metadata first')
    bad = [c for c in columns if BLOCKED.search(c)]
    if bad:
        raise UnsafeQuery(f'{src["id"]}: columns not allowed (free text or PII): {", ".join(bad)}')
    sql = (f'SELECT {", ".join(columns)}\nFROM `storm-wall-185017.{src["table"]}`\n'
           f'WHERE {part} >= {window_param}  -- partition pruning (safe lower bound)'
           + (f'\n  AND {where}' if where else ''))
    return dict(sql=sql, partition=part, maximum_bytes_billed=int(max_gb * 1e9), dry_run_first=True)


def run(ctx):
    pack = ctx.tool('context.read')
    states = ctx.input.get('states', [])
    out, gaps = {}, []
    for st in states:
        b = bindings(pack, st)
        if not b:
            gaps.append(st)
            continue
        out[st] = [dict(id=s['id'], table=s['table'], trust=s.get('trust'), freshness=s.get('freshness'),
                        proof=s['owe_states'][st]) for s in b]
    ctx.decide(kind='sources', title=f'Bound {len(out)} of {len(states)} states to proving sources',
               subject=dict(type='journey', id='draft'),
               summary=(f'{len(gaps)} state(s) have no proving source: {", ".join(gaps)}.' if gaps else 'Every state has a proving source.'),
               reasoning=[f'Knowledge pack {pack["version"]}: {len(pack["sources"])} sources.',
                          'Ranked by trust (system of record first) then freshness.'] + pack['cost_rules'][:2],
               evidence=[dict(type='source', label=st, ref=v[0]['table']) for st, v in out.items()][:10],
               confidence=0.85 if not gaps else 0.6, policy=pack['pii_rules'][:1], outcome='bound')
    return dict(bindings=out, gaps=gaps)
