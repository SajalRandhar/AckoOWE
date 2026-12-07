"""Source Discovery: bind journey states to proving sources and plan cost-safe queries.

GitHub-first (v2.1): the platform reads the pinned service code and mines the warehouse
tables that code actually links (state -> project.dataset.table) *before* any warehouse
catalog is touched. Only code-linked tables are ever queried — that is the cost control.
A state with no code-linked table is a gap, never a guess from the catalog.
"""
from __future__ import annotations

import ast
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


def mine_state_tables(read, sha: str) -> dict[str, list[dict]]:
    """Mine state -> warehouse-table links from pinned code, with file:line citations.

    Matches the deployment pattern teams actually use: a dict mapping
    '<state>' -> 'project.dataset.table' in service code (e.g. the read-only status
    API's STATE_TABLES). The citation is the evidence; nothing is inferred from a
    catalog when the code does not link it.
    """
    mined: dict[str, list[dict]] = {}
    try:
        files = [f for f in read('ls-tree', '-r', '--name-only', sha).split()
                 if f.endswith('.py') and not f.startswith('tests/')]
    except RuntimeError:
        return mined
    for f in files:
        try:
            tree = ast.parse(read('show', f'{sha}:{f}'))
        except (SyntaxError, RuntimeError):
            continue
        for node in tree.body:
            if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict)):
                continue
            for key, val in zip(node.value.keys, node.value.values):
                if not (isinstance(key, ast.Constant) and isinstance(key.value, str)
                        and isinstance(val, ast.Constant) and isinstance(val.value, str)):
                    continue
                state, table = key.value, val.value
                if '.' in state and table.count('.') == 2 and not table.startswith('.'):
                    mined.setdefault(state, []).append(dict(table=table, file=f, line=node.lineno))
    return mined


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
    sha = (ctx.input.get('sha') or '').strip()
    code_refs: dict[str, list[dict]] = {}
    if sha and sha != 'unbound' and 'git.read' in ctx.skill.tools:
        code_refs = mine_state_tables(lambda *a: ctx.tool('git.read', *a), sha)  # GitHub first
    out, gaps = {}, []
    for st in states:
        refs = code_refs.get(st) or []
        if refs:
            r = refs[0]
            out[st] = [dict(id=f'code·{r["file"]}:{r["line"]}', table=r['table'],
                            trust='code-verified binding at a pinned commit',
                            freshness=None,
                            proof=f'linked in code at {r["file"]}:{r["line"]}@{sha[:7]}')]
        else:
            gaps.append(st)
    ctx.decide(kind='sources', title=f'Bound {len(out)} of {len(states)} states to proving sources',
               subject=dict(type='journey', id='draft'),
               summary=(f'{len(gaps)} state(s) have no proving source: {", ".join(gaps)}.' if gaps else 'Every state has a proving source.'),
               reasoning=['GitHub first: warehouse tables are mined from the pinned service code before any '
                          'catalog is touched; only code-linked tables are queried (cost control).',
                          f'Mined {len(code_refs)} code-linked state→table bindings'
                          + (f' at commit {sha[:7]}.' if sha else ' (no code binding: candidate draft).'),
                          'States with no code-linked table are recorded as gaps — never guessed from the catalog.',
                          f'Knowledge pack {pack["version"]} ({len(pack["sources"])} sources) remains the catalog context '
                          'for trust, freshness and query planning.'] + pack['cost_rules'][:2],
               evidence=[dict(type='source', label=st, ref=v[0]['table']) for st, v in out.items()][:10],
               confidence=0.9 if not gaps else 0.6, policy=pack['pii_rules'][:1], outcome='bound')
    return dict(bindings=out, gaps=gaps)
