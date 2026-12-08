"""Journey Mapping Agent.

Reads the service source at a pinned commit (never the running process), derives the
customer state graph from what the code emits, links asynchronous hops through
publish/subscribe topics and declared integration callbacks, then calibrates SLAs and
owners from sample cases and CODEOWNERS. Every state and edge carries its evidence.
"""
from __future__ import annotations

import ast
import math
import subprocess
from collections import defaultdict
from pathlib import Path

from owe.world import source_for
from owe.skills.journey_mapping.monitor import fixture_proposal, measure_spans
from owe.skills.journey_mapping.properties import (
    ESCALATION_POLICY, RECOVERY_AUTOMATION_POLICY, percentiles,
    recommend_automation, recommend_escalation,
)
from owe.skills.journey_mapping import curls as curl_composer
from owe.skills.journey_mapping import validity

LABELS = {
    'checkout.started': 'Checkout started', 'payment.initiated': 'Payment initiated',
    'payment.captured': 'Payment captured', 'payment.failed': 'Payment failed',
    'policy.issued': 'Policy issued', 'policy.issuance_blocked': 'Issuance blocked',
    'document.generated': 'Policy PDF generated', 'document.sent': 'PDF sent to customer',
    'document.delivered': 'PDF delivered', 'document.bounced': 'Delivery bounced',
    'customer.action_initiated': 'Customer action initiated', 'policy.details_ready': 'Policy details ready',
    'vahan.upload_prepared': 'Vahan upload prepared', 'vahan.upload_submitted': 'Vahan upload submitted',
    'vahan.response_received': 'Vahan response received', 'vahan.policy_update_confirmed': 'Vahan policy update confirmed',
    'customer.status_visible': 'Customer status visible', 'support.contact_created': 'Support contact created',
    'recovery.confirmed': 'Recovery confirmed',
}
TEAMS = {'@acko/motor-growth': 'Motor Growth', '@acko/payments': 'Payments',
         '@acko/policy-platform': 'Policy Platform', '@acko/document-services': 'Document Services',
         '@acko/rto-integration': 'RTO Integration'}
from owe.skills.journey_mapping.properties import RECOVERY_QUEUES  # single definition lives with the policies


from owe.guardrail_rubric import assess as assess_guardrail


def label(event: str) -> str:
    return LABELS.get(event) or event.replace('.', ' ').replace('_', ' ').capitalize()


def git(read, *args) -> str:
    """All repository access goes through the granted read-only git tool."""
    return read(*args)


class _Fn:
    def __init__(self, node: ast.FunctionDef, file: str):
        self.node, self.file, self.name = node, file, node.name
        self.topics = []
        self.route = None
        for dec in node.decorator_list:
            if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Name) and dec.args:
                arg = dec.args[0]
                if dec.func.id == 'subscribe' and isinstance(arg, ast.Constant):
                    self.topics.append(arg.value)
                if dec.func.id == 'route':
                    self.route = tuple(a.value for a in dec.args if isinstance(a, ast.Constant))

    def ref(self, line=None):
        return dict(fn=self.name, file=self.file, line=line or self.node.lineno)


def _ops(stmt):
    out = []
    for node in ast.walk(stmt):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Name) and f.id in ('emit', 'publish') and node.args and isinstance(node.args[0], ast.Constant):
            out.append((f.id, node.args[0].value, node.lineno))
        elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
            out.append(('call', f'{f.value.id}.{f.attr}', node.lineno))
    return sorted(out, key=lambda o: o[2])


def _paths(stmts):
    cur = [([], False)]
    for stmt in stmts:
        nxt = []
        for ops, done in cur:
            if done:
                nxt.append((ops, done))
            elif isinstance(stmt, ast.If):
                for bops, bdone in _paths(stmt.body) + _paths(stmt.orelse or []):
                    nxt.append((ops + bops, bdone))
            elif isinstance(stmt, ast.Return):
                nxt.append((ops, True))
            else:
                nxt.append((ops + _ops(stmt), False))
        cur = nxt
    return cur


def analyse_code(repo, sha: str) -> dict:
    files = [f for f in git(repo, 'ls-tree', '-r', '--name-only', sha).split() if f.startswith('service/') and f.endswith('.py')]
    fns, callbacks = [], {}
    for file in files:
        src = git(repo, 'show', f'{sha}:{file}')
        tree = ast.parse(src)
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                fns.append(_Fn(node, file))
            if file.endswith('contracts.py') and isinstance(node, ast.Assign) and node.targets[0].id == 'CALLBACKS':
                callbacks = ast.literal_eval(node.value)
    subs = defaultdict(list)
    for fn in fns:
        for t in fn.topics:
            subs[t].append(fn)
    srcs = {f: git(repo, 'show', f'{sha}:{f}').splitlines() for f in files}
    handler_facts = {}
    for fn in fns:
        body = srcs[fn.file][fn.node.lineno - 1:fn.node.end_lineno]
        idem = next((fn.node.lineno + i for i, ln in enumerate(body) if 'exists(' in ln or 'already_' in ln), None)
        calls = sorted({o[1] for o in _ops(fn.node) if o[0] == 'call'})
        handler_facts[fn.name] = dict(file=fn.file, line=fn.node.lineno, topics=fn.topics, idempotent_line=idem,
                                      customer_facing=any(c.startswith('comms.') for c in calls),
                                      financial=any(c.startswith(('gateway.', 'refund')) for c in calls), calls=calls)
    emitters, edges, ends, starts = defaultdict(list), defaultdict(list), [], []
    seen = set()

    def walk(fn: _Fn, incoming):
        if (fn.name, incoming) in seen:
            return
        seen.add((fn.name, incoming))
        for ops, _ in _paths(fn.node.body):
            prev, topics, last_emit_line, emitted_here = incoming, [], None, False
            for kind, val, line in ops:
                if kind == 'emit':
                    if prev is None and val not in starts:
                        starts.append(val)
                    if fn.ref(line) not in emitters[val]:
                        emitters[val].append(fn.ref(line))
                    if prev and prev != val:
                        ev = fn.ref(line)
                        if ev not in edges[(prev, val)]:
                            edges[(prev, val)].append(ev)
                    prev, last_emit_line, emitted_here = val, line, True
                elif kind == 'publish':
                    topics.append((val, line))
                elif kind == 'call' and val in callbacks:
                    topics.extend((t, line) for t in callbacks[val])
            # Hops are asynchronous: they run after the handler returns, from its final state.
            ends.append(dict(fn=fn, state=prev, emitted_here=emitted_here, line=last_emit_line, topics=topics))
            for topic, _ in topics:
                for sub in subs.get(topic, []):
                    walk(sub, prev)

    entries = [fn for fn in fns if fn.route]
    for fn in entries:
        walk(fn, None)

    succ = defaultdict(set)
    for (a, b) in edges:
        succ[a].add(b)
    findings = []
    for end in ends:
        st = end['state']
        if not end['emitted_here'] or end['topics'] or not succ.get(st):
            continue
        others = [e for e in ends if e['state'] == st and e['topics'] and e['fn'] is not end['fn']]
        if not others:
            continue
        o = others[0]
        nxt = sorted(succ[st])
        findings.append(dict(
            kind='code_path_dead_end', state=st, severity='high',
            title=f'{end["fn"].name}() reaches “{label(st)}” but never requests the next step',
            detail=(f'{end["fn"].file}:{end["line"]} emits {st} and the path ends. The sibling path '
                    f'{o["fn"].name}() ({o["fn"].file}:{o["line"]}) publishes '
                    f'{", ".join(t for t, _ in o["topics"])}, which leads to {", ".join(label(n) for n in nxt)}.'),
            at=dict(fn=end['fn'].name, file=end['fn'].file, line=end['line']),
            sibling=dict(fn=o['fn'].name, file=o['fn'].file, line=o['line'], topics=[t for t, _ in o['topics']]),
        ))
    owners = {}
    try:
        for line in git(repo, 'show', f'{sha}:CODEOWNERS').splitlines():
            parts = line.split()
            if parts and not parts[0].startswith('#') and len(parts) >= 2:
                owners[parts[0].lstrip('/')] = parts[1]
    except (subprocess.CalledProcessError, RuntimeError):
        pass
    return dict(files=files, functions=len(fns), entries=[e.ref() for e in entries], emitters=dict(emitters),
                edges={f'{a}→{b}': v for (a, b), v in edges.items()}, start=next(iter(starts), None), starts=starts, findings=findings,
                owners=owners, callbacks=callbacks, subscribers={k: [f.name for f in v] for k, v in subs.items()},
                handlers=handler_facts)


def _pct(values, q):
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 2)


def sample_stats(events, states: set, edges: set, now: float):
    """Dwell per node (any exit) and per edge (a specific transition), with counts.

    Per-edge dwell answers "how long does this hop take?", which is a different
    question from the node's own dwell (the basis of its SLA target).
    """
    by_order = defaultdict(list)
    for e in events:
        if e.name in states:
            by_order[e.order_id].append(e)
    dwell, edge_dwell = defaultdict(list), defaultdict(list)
    stalled, entered, observed = defaultdict(int), defaultdict(int), defaultdict(int)
    for evs in by_order.values():
        evs.sort(key=lambda e: e.t)
        for i, e in enumerate(evs):
            entered[e.name] += 1
            nxt = next((n for n in evs[i + 1:] if (e.name, n.name) in edges), None)
            if nxt:
                dwell[e.name].append(nxt.t - e.t)
                edge_dwell[(e.name, nxt.name)].append(nxt.t - e.t)
                observed[(e.name, nxt.name)] += 1
            elif now - e.t > 60:
                stalled[e.name] += 1
    return dwell, stalled, entered, observed, len(by_order), edge_dwell


def suggest_sla(p50, kind):
    """Return a proposed target in minutes and its honest provenance."""
    if p50 is not None:
        return max(0.01, round(p50, 2)), 'observed p50 in the synthetic sample'
    # These are explicit demo estimates, not measured or approved customer SLAs.
    return (60 if kind == 'exception' else 30), 'provisional demo estimate; no measured exit duration'


def display_duration(minutes):
    if minutes is None:
        return None, None
    if minutes < 1:
        return round(minutes * 60, 1), 'seconds'
    if minutes >= 2880:
        return round(minutes / 1440, 2), 'days'
    return round(minutes, 2), 'minutes'


def ownership_candidates(read, sha, files):
    """Advisory Git ownership signals; CODEOWNERS remains a separate source."""
    result = {}
    for file in files:
        try:
            authors = git(read, 'log', '--format=%an', sha, '--', file).splitlines()
            counts = defaultdict(int)
            for author in authors:
                counts[author] += 1
            recent = [dict(zip(('sha', 'author', 'subject'), row.split('|', 2)))
                      for row in git(read, 'log', '-3', '--format=%H|%an|%s', sha, '--', file).splitlines()
                      if row.count('|') >= 2]
            result[file] = dict(top_five=[dict(author=a, commits=n) for a, n in
                                          sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:5]],
                                last_three=recent, status='candidate_not_confirmed')
        except RuntimeError:
            result[file] = dict(top_five=[], last_three=[], status='git_history_unavailable')
    return result


TIER_EXEC = {'autonomous': 'Doer Agent', 'assisted': 'Doer draft + human sign-off', 'restricted': 'Human owner'}


def recommend_guardrail(st, code, succ):
    """Baseline tier for recovering a run stuck in this state (Journey Manager can change it)."""
    if st['kind'] in ('success', 'closed'):
        return None
    if st['kind'] == 'exception':
        return dict(tier='restricted', rubric=['exception'], action=None, reason='Designed business exception: needs a person (e.g. KYC override, contact customer).')
    nxt = [n for n in succ.get(st['id'], []) if not any(w in n for w in ('failed', 'blocked', 'bounced'))]
    emitters = [r['fn'] for n in nxt for r in code['emitters'].get(n, [])]
    facts = [code['handlers'][f] for f in emitters if code['handlers'].get(f, {}).get('topics')]
    if not facts:
        return dict(tier='restricted', rubric=['external'], action=None, reason='Next step is driven by an external callback; no internal command to re-send.')
    h = facts[0]
    topic = h['topics'][0]
    ref = f"{h['file']}:{h['line']}"
    external = {t for ts in code['callbacks'].values() for t in ts}
    if topic in external:
        return dict(tier='restricted', rubric=['external'], action=None, evidence=ref,
                    reason=f'Next step arrives as an external callback ({topic}); a person reconciles with the provider.')
    if h['financial']:
        return dict(tier='restricted', rubric=['money'], calls=h['calls'], action=f'resend:{topic}', topic=topic, evidence=ref,
                    reason=f'Handler for {topic} moves money ({", ".join(h["calls"])}).')
    if h['customer_facing']:
        return dict(tier='assisted', rubric=['customer'], calls=h['calls'], action=f'resend:{topic}', topic=topic, evidence=ref,
                    reason=f'Handler for {topic} contacts the customer ({", ".join(h["calls"])}); a human signs off.')
    if h['idempotent_line']:
        return dict(tier='autonomous', rubric=['idempotent'], calls=h['calls'], action=f'resend:{topic}', topic=topic, evidence=f"{h['file']}:{h['idempotent_line']}",
                    reason=f'Handler for {topic} has an idempotency guard at line {h["idempotent_line"]}; re-sending is safe.')
    return dict(tier='restricted', rubric=['no_idempotency'], calls=h['calls'], action=f'resend:{topic}', topic=topic, evidence=ref,
                reason=f'No idempotency guard was found for {topic}; repeat effects need human review.')


def draft_journey(repo, sha: str, events, now: float, intent: str,
                  ops_read=None, hosts: dict | None = None, service: str | None = None,
                  code: dict | None = None, bindings: dict | None = None) -> dict:
    code = analyse_code(repo, sha) if code is None else code
    bindings = bindings or {}
    service = service or Path(git(repo, 'rev-parse', '--show-toplevel')).name
    routes = curl_composer.scan_routes(repo, sha)
    registry = hosts or {}
    verification = {}
    source_gaps = [] if code['emitters'] else ['No reachable emitted states were found at the pinned commit.']
    for sid in code['emitters']:
        probe = curl_composer.compose_verification(sid, routes, registry, service, sha)
        verdict = validity.assess(dict(emitters=code['emitters'][sid], verification_curl=probe))
        if verdict['valid']:
            verification[sid] = probe
        else:
            source_gaps.append(f"{sid} — {'; '.join(verdict['missing'])}")
    names = set(verification)
    ownership = ownership_candidates(repo, sha, code['files']) if names else {}
    edge_pairs = {tuple(k.split('→')) for k in code['edges'] if all(sid in names for sid in k.split('→'))}
    dwell, stalled, entered, observed, n_cases, edge_dwell = sample_stats(events, names, edge_pairs, now)
    succ = defaultdict(list)
    nonterminal = {edge.split('→')[0] for edge in code['edges']}
    for a, b in sorted(edge_pairs):
        succ[a].append(b)
    order, frontier = [], [code['start']]
    while frontier:  # breadth-first order for display
        s = frontier.pop(0)
        if s in names and s not in order:
            order.append(s)
            frontier.extend(sorted(succ[s], key=lambda x: ('failed' in x or 'blocked' in x or 'bounced' in x, x)))
    order += sorted(names - set(order))
    states = []
    for sid in order:
        emit_refs = code['emitters'].get(sid, [])
        team_handle = next((code['owners'].get(r['file']) for r in emit_refs if code['owners'].get(r['file'])), None)
        terminal = sid not in nonterminal
        if sid == code['start']:
            kind = 'start'
        elif not terminal:
            kind = 'step'
        elif any(w in sid for w in ('delivered', 'accessible', 'completed', 'visible', 'confirmed')):
            kind = 'success'
        elif 'payment.failed' == sid:
            kind = 'closed'
        else:
            kind = 'exception'
        p50, p95 = _pct(dwell[sid], .5), _pct(dwell[sid], .95)
        stalled_pct = round(100 * stalled[sid] / entered[sid], 1) if entered[sid] else 0
        notes = []
        if kind in ('step', 'start') and stalled_pct >= 5:
            notes.append(f'{stalled_pct}% of {entered[sid]} sampled runs never left this state within 60 min.')
        recovery = next((q for w, q in RECOVERY_QUEUES if w in sid), None)
        conf = 'high' if emit_refs and entered[sid] >= 30 else 'medium' if emit_refs else 'low'
        target, basis = suggest_sla(p50, kind)
        value, unit = display_duration(target)
        states.append(dict(
            id=sid, label=label(sid), kind=kind,
            actor='System' if kind != 'exception' else 'Operations or system; confirm owner',
            sla_min=None if kind in ('success', 'closed') else target,
            breach_threshold_min=None if kind in ('success', 'closed') else (
                max(5, int(math.ceil(p95 * 1.5 / 5.0) * 5)) if p95 is not None else target),
            sla_value=None if kind in ('success', 'closed') else value,
            sla_unit=None if kind in ('success', 'closed') else unit,
            owner=TEAMS.get(team_handle, team_handle or 'Unassigned'), owner_handle=team_handle,
            owner_candidates={r['file']: ownership.get(r['file']) for r in emit_refs},
            recovery_owner=recovery or (TEAMS.get(team_handle, 'Unassigned') + ' on-call'),
            emitters=emit_refs, source=dict(zip(('name', 'table'), source_for(sid))),
            live_sources=(bindings.get(sid) or {}).get('sources') or [],
            stats=dict(entered=entered[sid], p50=p50, p95=p95, stalled_pct=stalled_pct, n=len(dwell[sid])),
            confidence=conf, notes=notes,
            sla_basis=basis if kind not in ('success', 'closed') else 'terminal; no dwell target',
            sla_status='proposed_not_approved',
            clock_start=f'Authoritative {sid} event',
            stop_condition='Next authoritative state event on a verified transition' if not terminal else 'Promise outcome proof',
            race_condition='Reconcile duplicate and late events by journey and attempt identity; preserve original clock.',
            approval=None,
        ))
    for st in states:
        st['guardrail'] = recommend_guardrail(st, code, succ) or dict(
            tier='restricted', rubric=['terminal'], action=None, reason='Terminal state has no recovery action.')
        st['guardrail']['recommended'] = st['guardrail']['tier']
        st['guardrail'] = assess_guardrail(st['guardrail'])
    edges = [dict(id=k, **{'from': k.split('→')[0], 'to': k.split('→')[1]}, evidence=v,
                  observed=observed.get(tuple(k.split('→')), 0),
                  stats=percentiles(edge_dwell.get(tuple(k.split('→')), [])))
             for k, v in code['edges'].items() if tuple(k.split('→')) in edge_pairs]

    # ---- per-node properties: SLA basis, escalation, recovery automation, cURLs ----
    # Every default below is a versioned policy (properties.py); the Journey Manager
    # can change any of them per node, and the engine records the change and resets
    # that node's approval. Nothing here grants a tool.
    ops_routes, ops_sha, ops_origin = [], None, None
    if ops_read is not None:
        try:
            ops_sha = ops_read('rev-parse', 'HEAD').strip()
            ops_routes = curl_composer.scan_routes(ops_read, ops_sha)
            ops_origin = f'{ops_sha[:7]}'
        except RuntimeError:
            ops_routes = []  # ops console unreachable: recovery curls degrade to gaps, never guesses
    for st in states:
        emitter_calls = sorted({c for r in st['emitters']
                                for c in (code['handlers'].get(r['fn']) or {}).get('calls', [])})
        queue = next((q for w, q in RECOVERY_QUEUES if w in st['id']), None)
        g = st['guardrail']
        st['node_id'] = st['id']
        st['sla_percentiles'] = percentiles(dwell[st['id']])
        st['sla_percentile'] = 'p50'
        st['escalation_node'], st['escalation_reason'] = recommend_escalation(st['kind'], emitter_calls, queue)
        st['next_best_sla'] = st['sla_min'] if st['escalation_node'] else None
        st['verification_curl'] = verification[st['id']]
        st['recovery_curl'] = curl_composer.compose_recovery(
            st['id'], g, routes, ops_routes, registry, service, sha, ops_sha=ops_sha)
        automation, basis = recommend_automation(st['recovery_curl'], g)
        st['recovery_automation'] = automation
        st['recovery_automation_basis'] = basis
        st['recovery_automation_default'] = automation
        h = next((code['handlers'].get(r['fn']) for r in st['emitters']
                  if code['handlers'].get(r['fn'])), None) or {}
        st['retry_safety'] = dict(
            tier=g.get('tier'), floor=g.get('floor'), rubric=g.get('rubric'),
            idempotent_line=h.get('idempotent_line'), financial=h.get('financial'),
            safe_to_repeat=(g.get('floor') == 'autonomous'),
            evidence=(f"{h['file']}:{h['idempotent_line']}" if h.get('idempotent_line') else g.get('evidence')),
            summary=('Handler has an idempotency guard; re-sending is safe.' if h.get('idempotent_line')
                     else 'No idempotency guard found on the emitting handler; a person reviews repeats.'),
        )
        st['evidence_tiers'] = dict(
            sla='observed_sample' if (st['stats']['n'] or 0) > 0 else 'demo_estimate',
            timings='observed_sample' if (st['stats']['n'] or 0) > 0 else 'unmeasured',
            owner='candidate · CODEOWNERS + Git history',
            escalation=f'policy · escalation rule v{ESCALATION_POLICY["version"]}',
            recovery_automation=f'policy · automation v{RECOVERY_AUTOMATION_POLICY["version"]} + guardrail rubric floor',
            verification_curl=(st['verification_curl'] or {}).get('tier'),
            recovery_curl=(st['recovery_curl'] or {}).get('tier'),
            retry_safety=f'code@{sha[:7]}',
        )
        st['validity'] = validity.assess(st)
    for st in states:
        st['lineage'] = dict(incoming=[e['from'] for e in edges if e['to'] == st['id']],
                             outgoing=[e['to'] for e in edges if e['from'] == st['id']],
                             summary=f"{st['label']} is emitted by {', '.join(r['fn'] + '()' for r in st['emitters']) or 'an unverified step'}.")
    findings = [finding for finding in code['findings'] if finding['state'] in names]
    return dict(states=states, edges=edges, findings=findings, source_gaps=source_gaps,
                **({'publishable': False} if source_gaps or not states else {}), code=dict(
        files=code['files'], functions=code['functions'], entries=code['entries'], callbacks=code['callbacks'],
        subscribers=code['subscribers'], owners=code['owners'], handlers=code['handlers']), sample=dict(cases=n_cases, window_min=round(now)),
        intent=intent, sha=sha, host_registry_origin=registry.get('origin') if registry else None,
        ops_commit=ops_origin)


def _case_paths(code: dict, hints: set[str]):
    """Find entry paths that share emitted state IDs with the case investigation."""
    successors = defaultdict(list)
    for edge in code['edges']:
        a, b = edge.split('→')
        successors[a].append(b)
    for start in code['starts']:
        reached, frontier = set(), [start]
        while frontier:
            sid = frontier.pop()
            if sid not in reached:
                reached.add(sid)
                frontier.extend(successors[sid])
        hits = len(reached & hints)
        # A single shared downstream event cannot identify the whole journey.
        if start in hints or hits >= 2:
            yield hits, {
                **code, 'start': start,
                'emitters': {sid: refs for sid, refs in code['emitters'].items() if sid in reached},
                'edges': {edge: refs for edge, refs in code['edges'].items()
                          if all(sid in reached for sid in edge.split('→'))},
            }


def _draft_case(ctx, handoff: dict) -> dict:
    bindings = handoff.get('states') or {}
    hints = set(bindings)
    matches = []
    for service, read in _case_source_candidates(ctx):
        try:
            sha = git(read, 'rev-parse', 'HEAD').strip()
            code = analyse_code(read, sha)
        except (RuntimeError, SyntaxError):
            continue
        matches.extend((hits, service, read, sha, scoped) for hits, scoped in _case_paths(code, hints))

    most_hits = max((match[0] for match in matches), default=0)
    best = [match for match in matches if match[0] == most_hits]
    if len(best) == 1:
        _, service, read, sha, code = best[0]
        events = ctx.tool('events.read') if 'events.read' in ctx.skill.tools else []
        hosts = ctx.tool('deployments.read') if 'deployments.read' in ctx.skill.tools else None
        draft = draft_journey(read, sha, events, ctx.now, ctx.input['intent'],
                              hosts=hosts, service=service, code=code, bindings=bindings)
        unmatched = [sid for sid in bindings if sid not in code['emitters']]
        mapped = {s['id'] for s in draft['states']}
        draft['case_binding'] = dict(service=service, sha=sha, bound=sorted(mapped),
                                     unbound=[sid for sid in bindings if sid not in mapped])
    else:
        reason = ('Multiple source paths match the case equally; verify the owning journey entry point.'
                  if best else 'No authorized source path could be identified from the case’s state IDs.')
        draft = dict(states=[], edges=[], findings=[], code={}, sample=dict(cases=0, window_min=0),
                     intent=ctx.input['intent'], sha='unbound', source_gaps=[reason])
        unmatched = list(bindings)
    for sid in unmatched:
        gap = (bindings[sid].get('gap') or {}).get('missing')
        draft['source_gaps'].append(f'{sid} — {gap or "No emitting code on the selected source path."}')

    draft.update(publishable=False, handoff_case=handoff.get('case'))
    states = draft['states']
    source = draft.get('case_binding')
    ctx.decide(
        kind='draft', title='Mapped operational states from pinned code' if states else 'Journey mapping needs sources',
        subject=dict(type='journey', id=handoff.get('case') or 'candidate'),
        summary=(f"{len(states)} operational states and {len(draft['edges'])} evidenced transitions"
                 + (f" from {source['service']}@{source['sha'][:7]}." if source else " found.")),
        reasoning=['Case state IDs anchor the research to a source path. The reachable emitted states and '
                   'transitions come from pinned code.',
                   'Only states with a bound proof signal and a passive verification curl enter the draft.'],
        evidence=[dict(type='code', label=f"{ref['fn']}() {ref['file']}:{ref['line']}",
                       ref=f"@{draft['sha'][:7]}") for st in states for ref in st['emitters'][:1]][:8],
        policy=['Journey approval reviews the configuration. Publication into monitoring requires verified runtime sources.'],
        outcome='draft' if states else 'needs_sources',
    )
    return draft


def _case_source_candidates(ctx):
    """Pinned, code-scoped sources a case journey may bind to: case repositories, then the primary service."""
    out = []
    for service in ctx.input.get('case_services') or []:
        if 'case.read' in ctx.skill.tools:
            out.append((service, (lambda s: lambda *a: ctx.tool('case.read', s, *a))(service)))
    if ctx.input.get('case_primary', True) and 'git.read' in ctx.skill.tools:
        out.append((ctx.input.get('service') or 'service', lambda *a: ctx.tool('git.read', *a)))
    return out


def run(ctx):
    """Skill entrypoint. Input: intent, sha. Output: draft journey graph with evidence.

    Optional input `vahan_attempts` ({mode, issued_from, issued_to, limit}) adds GBQ upload-attempt evidence.
    """
    draft = _run(ctx)
    request = ctx.input.get('vahan_attempts')
    if request and 'warehouse.vahan_attempts' in ctx.skill.tools:
        try:
            evidence = ctx.tool('warehouse.vahan_attempts', **({'mode': 'summary'} | dict(request)))
        except ValueError as exc:
            draft.setdefault('source_gaps', []).append(str(exc))
            ctx.decide(kind='evidence', title='Vahan upload attempts unavailable', summary=str(exc),
                       reasoning=[str(exc)], outcome='needs_sources')
        else:
            draft['attempt_evidence'] = evidence
            src = evidence['source']
            ctx.decide(kind='evidence', title='Attached GBQ Vahan upload attempts',
                       summary=f"{evidence['row_count']} {evidence['mode']} rows from BigQuery job {src['job_id']}.",
                       reasoning=evidence['caveats'],
                       evidence=[dict(type='table', label=t['ref'], ref=src['job_id']) for t in src['tables']],
                       policy=['Read-only. Rows carry a masked policy_ref; SCHEDULED is not evidence of an upload.'],
                       outcome='evidence')
    return draft


def _run(ctx):
    if ctx.input.get('warehouse_journey') == 'vahan':
        try:
            draft = ctx.tool('warehouse.vahan_mapping', ctx.input['intent'])
        except ValueError as exc:
            gaps = [str(exc)]
            ctx.decide(kind='draft', title='Production Vahan evidence unavailable', summary=gaps[0],
                       reasoning=gaps, outcome='needs_sources')
            return dict(intent=ctx.input['intent'], sha='unbound', states=[], edges=[], findings=[],
                        sample=dict(cases=0, window_min=0), source_gaps=gaps)
        for node in draft['states']:
            node['sla_value'], node['sla_unit'] = display_duration(node['sla_min'])
            node['validity'] = validity.assess(node)
        evidence = draft['warehouse_evidence']
        ctx.decide(kind='draft', title='Mapped Vahan upload from production BigQuery',
                   summary=f"{len(draft['states'])} warehouse-backed states and {len(draft['edges'])} observed transitions.",
                   evidence=[dict(type='table', label=evidence['table'], ref=evidence['job_id'])],
                   reasoning=['Transitions follow recorded timestamps for the same policy version and endpoint.',
                              *draft['source_gaps']], outcome='draft')
        return draft
    if ctx.input.get('handoff') is not None:
        return _draft_case(ctx, ctx.input['handoff'])
    sha = ctx.input['sha']
    read = lambda *a: ctx.tool('git.read', *a)
    events = ctx.tool('events.read')
    ops_read = None
    if 'ops.read' in ctx.skill.tools:
        ops_read = lambda *a: ctx.tool('ops.read', *a)
    hosts = ctx.tool('deployments.read') if 'deployments.read' in ctx.skill.tools else None
    draft = draft_journey(read, sha, events, ctx.now, ctx.input['intent'],
                          ops_read=ops_read, hosts=hosts, service=ctx.input.get('service'))
    draft['monitor_span_p50_s'] = measure_spans(draft, events)
    draft['analyst_monitor'] = fixture_proposal(draft)
    steps = [s for s in draft['states'] if s['kind'] in ('start', 'step')]
    n_edges, findings = len(draft['edges']), draft['findings']
    esc = [s['id'] for s in draft['states'] if s['escalation_node']]
    evidence = [dict(type='code', label=f"{r['fn']}()", ref=f"{r['file']}:{r['line']}@{sha[:7]}")
                for s in draft['states'] for r in s['emitters'][:1]]
    evidence += [dict(type='finding', label=f['title'], ref=f"{f['at']['file']}:{f['at']['line']}@{sha[:7]}") for f in findings]
    if draft.get('host_registry_origin'):
        evidence.append(dict(type='infra', label=f"host registry · {draft['host_registry_origin']}",
                             ref='deployment manifests scanned across all branches'))
    low = [s['label'] for s in draft['states'] if s['confidence'] == 'low']
    ctx.decide(
        kind='draft', title=f"Drafted journey from {sha[:7]}",
        subject=dict(type='journey', id='draft'),
        summary=(f"{len(draft['states'])} states and {n_edges} transitions derived from code; state targets proposed from "
                 f"{draft['sample']['cases']} synthetic sample cases where measurable; owner candidates from CODEOWNERS and Git history."
                 + (f" {len(findings)} code risk(s) flagged." if findings else '')),
        reasoning=[
            f"Parsed {len(draft['code']['files'])} service files ({draft['code']['functions']} functions) at commit {sha[:7]}.",
            f"Entry points: {', '.join(e['fn'] + '()' for e in draft['code']['entries'])}. "
            'Only emitted states with a passive, state-specific verification probe are mapped.',
            'Asynchronous hops linked through publish/subscribe topics and the integration contract (service/contracts.py).',
            f"Proposed state target = observed p50 dwell for {len(steps)} in-flight states when measured; otherwise labeled demo estimate. "
            f"Each edge carries its own observed p50/p95 and sample count.",
            'Top five contributors and last three commits are advisory ownership signals; recovery queues by exception type.',
            'Guardrail tier per state from the handler that would be re-run: idempotency guard → Autonomous; '
            'customer contact → Assisted; money movement or designed exception → Restricted.',
            f"Escalation rule v{ESCALATION_POLICY['version']}: promise-met terminals, stranded-customer states and "
            f"money-touching steps become escalation nodes ({len(esc)} of {len(draft['states'])}); the Analyst re-checks "
            'stuck runs there on the SLA cadence, then on the next-best SLA.',
            f"Recovery automation v{RECOVERY_AUTOMATION_POLICY['version']}: write recoveries default to a human, read-only "
            'ones to the AI agent; the rubric floor is a recommendation the Journey Manager may override per node, recorded on the node.',
            'Verification and recovery cURLs composed from pinned routes and the host registry '
            f'({draft.get("host_registry_origin") or "no registry: gaps, never guesses"}); '
            'dangerous GETs are filtered; cURLs are documentation the platform never executes.',
        ] + [f"Code risk: {f['detail']}" for f in findings],
        evidence=evidence,
        confidence=0.9 if not low else 0.7,
        alternatives=[dict(option='Infer states from warehouse tables only',
                           why_not='Tables show snapshots, not transitions; code shows which step should follow.')],
        policy=['Draft only. Nothing is monitored until a Journey Manager approves.',
                'cURLs are documentation-only and never executed by the platform.'],
        outcome='draft' if draft['states'] else 'needs_sources',
    )
    return draft
