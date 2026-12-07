"""Analyst Agent: overdue runs → precise, evidenced problems.

For every state with runs needing attention it asks: which attribute separates the stuck
customers from everyone who passed through the same state? It measures coverage (share
of stuck runs with the value) and lift (coverage ÷ baseline share), then ties the
segment to code: the handler that emitted the state, errors logged after it, and the
mapping agent's code-risk findings.
"""
from __future__ import annotations

from collections import Counter, defaultdict

SEG_TEXT = {
    ('payment_method', 'upi_intent'): 'UPI intent payments', ('payment_method', 'upi_collect'): 'UPI collect payments',
    ('payment_method', 'card'): 'card payments', ('payment_method', 'netbanking'): 'netbanking payments',
    ('add_ons', '2+'): 'policies with 2+ add-ons', ('add_ons', '1'): 'policies with 1 add-on',
    ('add_ons', '0'): 'policies without add-ons', ('kyc_status', 'mismatch'): 'KYC mismatch',
    ('email', 'undeliverable'): 'undeliverable email address',
}
ATTRS = ('payment_method', 'add_ons', 'kyc_status', 'email', 'app_version', 'city', 'vehicle')
LOOKBACK = 360


def seg_text(dim, val):
    if (dim, val) in SEG_TEXT:
        return SEG_TEXT[(dim, val)]
    if dim == 'emitter':
        return f'runs emitted by {val}()'
    if dim == 'error':
        return f'runs that logged {val}'
    return f'{dim.replace("_", " ")} = {val}'


def dims(run, order, errors, state):
    h = next((x for x in run['history'] if x['state'] == state), None)
    entered = h['t'] if h else run['entered']
    err = next((e for e in errors.get(run['id'], []) if e['t'] >= entered - 1e-6), None)
    return dict(payment_method=order.payment_method, add_ons='2+' if order.add_ons >= 2 else str(order.add_ons),
                kyc_status=order.kyc_status, email='valid' if order.email_ok else 'undeliverable',
                app_version=order.app_version, city=order.city, vehicle=order.vehicle,
                emitter=h['handler'] if h else '?',
                error=f"{err['type']} in {err['handler']}()" if err else 'none'), err


def lift_table(stuck, base):
    rows = []
    if not stuck or not base:
        return rows
    for dim in ATTRS + ('emitter', 'error'):
        sc = Counter(d[dim] for d in stuck)
        bc = Counter(d[dim] for d in base)
        for val, n in sc.items():
            cov = n / len(stuck)
            share = bc.get(val, 0) / len(base) or 1 / len(base)
            rows.append(dict(dim=dim, value=val, coverage=round(cov, 3), baseline=round(share, 3),
                             lift=round(cov / share, 2), stuck=n, base=bc.get(val, 0)))
    rows.sort(key=lambda r: (-(r['coverage'] * min(r['lift'], 10)), r['dim']))
    return rows


def fmt_age(minutes):
    return f'{int(minutes)} min' if minutes < 90 else f'{minutes / 60:.1f} h'


def run(ctx):
    journey = ctx.tool('journey.read')
    version = next(v for v in journey['versions'] if v['id'] == journey['active'])
    states, runs = version['index'], ctx.tool('runs.read')
    orders, problems = ctx.tool('orders.read'), ctx.tool('problems.read')
    findings = (journey.get('draft') or {}).get('findings', [])
    errors = defaultdict(list)
    for e in ctx.tool('errors.read'):
        errors[e['order_id']].append(e)
    tickets = ctx.tool('tickets.read')
    succ = defaultdict(list)
    pred = defaultdict(list)
    for e in version['edges']:
        succ[e['from']].append(e['to'])
        pred[e['to']].append(e['from'])
    now = ctx.now
    attention = [runs[i] for i in ctx.input['attention'] if i in runs]
    by_state = defaultdict(list)
    for r in attention:
        by_state[r['state']].append(r)
    label = lambda s: states[s]['label']
    out_problems, updates = [], {}
    sig_to_id = {p['signature']: pid for pid, p in problems.items()}
    next_id = len(problems) + 1

    for state, stuck_runs in by_state.items():
        st = states[state]
        base_states = [state] if st['kind'] != 'exception' else pred[state] or [state]
        base_runs = [r for r in runs.values()
                     if any(h['state'] in base_states and now - h['t'] <= LOOKBACK for h in r['history'])]
        groups, remaining = [], stuck_runs
        for _ in range(2):  # a state can hide more than one problem
            if len(remaining) < (1 if st['kind'] == 'exception' else 3):
                break
            sd = [dims(r, orders[r['id']], errors, state)[0] for r in remaining]
            bd = [dims(r, orders[r['id']], errors, state)[0] for r in base_runs]
            table = lift_table(sd, bd)
            strong = [t for t in table if t['coverage'] >= .6 and t['lift'] >= 1.5]
            attr = next((t for t in strong if t['dim'] in ATTRS), None)
            code = next((t for t in strong if t['dim'] in ('error', 'emitter')), None)
            if st['kind'] == 'exception':
                code = None if not code or code['dim'] == 'emitter' else code
            primary = attr or code
            if not primary:
                groups.append((remaining, None, None, table))
                break
            match = [r for r, d in zip(remaining, sd) if d[primary['dim']] == primary['value']]
            groups.append((match, attr, code, table))
            remaining = [r for r in remaining if r not in match]

        for members, attr, code, table in groups:
            primary = attr or code
            ident = code if code and code['dim'] == 'error' else primary  # the cause, not the symptom, names the problem
            signature = f"{state}|{ident['dim']}={ident['value']}" if ident else f'{state}|*'
            prior = next((pp for pp in problems.values() if pp['state'] == state and pp.get('signature') != signature
                          and attr and pp.get('segment') and pp['segment']['dim'] == attr['dim'] and pp['segment']['value'] == attr['value']), None)
            if prior and not code:
                signature = prior['signature']
            pid = sig_to_id.get(signature)
            if not pid:
                pid = f'P-{next_id:03d}'
                next_id += 1
                sig_to_id[signature] = pid
            nxt = [s for s in succ[state] if states[s]['kind'] != 'exception'] or succ[state]
            seg = seg_text(primary['dim'], primary['value']) if primary else 'no dominant segment'
            paid = any('captured' in h['state'] for h in members[0]['history'])
            evidence, reasoning, root = [], [], None
            cls, conf = 'unknown', 0.45
            if st['kind'] == 'exception':
                cls = 'operational'
                reason = Counter(h['attrs'].get('reason') for r in members for h in r['history'] if h['state'] == state)
                rtxt = reason.most_common(1)[0][0] if reason else None
                title = f'{label(state)}: {seg} needs a specialist'
                hypothesis = (f'The service raised the business exception “{label(state)}”'
                              + (f' with reason {rtxt}' if rtxt else '')
                              + f' for {seg}. Automation cannot clear it; {st["recovery_owner"]} must act.')
                conf = 0.9 if attr and attr['coverage'] >= .9 else 0.7
                reasoning.append(f'State is a designed exception; reason attribute on the event: {rtxt or "none"}.')
            elif code and code['dim'] == 'error':
                errs = [e for r in members for e in errors.get(r['id'], []) if f"{e['type']} in {e['handler']}()" == code['value']]
                e0 = errs[-1]
                cls = 'code_defect'
                root = dict(kind='error', fn=e0['handler'], file=e0['file'], line=e0['line'], code=e0['code'],
                            error=e0['type'], message=e0['message'], sha=e0['sha'],
                            samples=[e['message'] for e in errs[-5:]])
                title = f'{label(nxt[0]) if nxt else "Next step"} fails for {seg}: {e0["type"]} in {e0["handler"]}()'
                hypothesis = (f'{e0["handler"]}() raises {e0["type"]} at {e0["file"]}:{e0["line"]} (`{e0["code"]}`) '
                              f'for {round(code["coverage"] * 100)}% of stuck runs, e.g. “{e0["message"]}”. '
                              f'The run never reaches {label(nxt[0]) if nxt else "the next state"}.')
                evidence.append(dict(type='log', label=f'{len(errs)} error log lines', ref=f'{e0["file"]}:{e0["line"]}@{e0["sha"]}'))
                conf = .4 + .3 * code['coverage'] + .15 * min(code['lift'], 5) / 5 + .1
            elif code and code['dim'] == 'emitter':
                f = next((f for f in findings if f['kind'] == 'code_path_dead_end' and f['state'] == state
                          and f['at']['fn'] == code['value']), None)
                if f:
                    cls = 'code_defect'
                    root = dict(kind='dead_end', fn=f['at']['fn'], file=f['at']['file'], line=f['at']['line'],
                                sibling=f['sibling'], missing=f['sibling']['topics'], finding=f['title'])
                    title = f'{seg[0].upper() + seg[1:]} reach “{label(state)}” but never move to “{label(nxt[0])}”'
                    hypothesis = (f'Every stuck run entered “{label(state)}” through {f["at"]["fn"]}() '
                                  f'({f["at"]["file"]}:{f["at"]["line"]}), which never publishes '
                                  f'{", ".join(f["sibling"]["topics"])}. The sibling {f["sibling"]["fn"]}() does, and its runs '
                                  f'complete normally.')
                    evidence.append(dict(type='finding', label=f['title'], ref=f'{f["at"]["file"]}:{f["at"]["line"]}'))
                    conf = .4 + .3 * code['coverage'] + .15 * min(code['lift'], 5) / 5 + .1
                else:
                    title = f'Stuck at “{label(state)}” · {seg}'
                    hypothesis = f'Stuck runs share the emitting handler {code["value"]}() but no code risk was found.'
            else:
                title = f'Stuck at “{label(state)}” · {seg}'
                hypothesis = 'No attribute or code path separates these runs from healthy ones. Needs a human investigation.'
            if len(members) >= 10:
                conf += .05
            conf = min(conf, .97)
            open_ids = [r['id'] for r in members]
            ages = [now - r['entered'] for r in members]
            premium = sum(orders[i].premium for i in open_ids)
            tix = [dict(order=i, **tickets[i]) for i in open_ids if i in tickets]
            headline = (f'{len(open_ids)} customer{"s" if len(open_ids) != 1 else ""} '
                        f'{"who have paid " if paid else ""}stuck at “{label(state)}” — {seg}. '
                        + (f'Expected “{label(nxt[0])}” within {st["sla_min"]} min; ' if nxt and st['kind'] != 'exception' else f'Recovery window {st["sla_min"]} min; ')
                        + f'oldest waiting {fmt_age(max(ages))}.')
            top = [t for t in table if t['dim'] in ATTRS + ('emitter', 'error')][:6]
            reasoning = [
                f'{len(stuck_runs)} run(s) need attention at “{label(state)}”; compared with {len(base_runs)} runs that passed '
                f'through {"/".join(label(s) for s in base_states)} in the last {LOOKBACK // 60} h.',
            ] + ([f'Segment: {seg} covers {round(attr["coverage"] * 100)}% of stuck runs vs {round(attr["baseline"] * 100)}% '
                  f'baseline (lift {attr["lift"]}×).'] if attr else []) + (
                [f'Code signal: {code["dim"]} = {code["value"]} covers {round(code["coverage"] * 100)}% (lift {code["lift"]}×).'] if code else []
            ) + reasoning + [f'Classified as {cls.replace("_", " ")}.']
            evidence = [dict(type='segment', label=f'{t["dim"]} = {t["value"]}',
                             ref=f'{round(t["coverage"] * 100)}% of stuck vs {round(t["baseline"] * 100)}% baseline · lift {t["lift"]}×')
                        for t in top[:4]] + evidence
            if tix:
                evidence.append(dict(type='voice', label=f'{len(tix)} customer contact(s)', ref=tix[0]['text']))
            prev = problems.get(pid)
            p = dict(id=pid, signature=signature, state=state, state_label=label(state), expected=nxt,
                     segment=dict(dim=primary['dim'], value=primary['value'], text=seg, coverage=primary['coverage'],
                                  lift=primary['lift']) if primary else None,
                     lift_table=top, cls=cls, title=title, headline=headline, hypothesis=hypothesis, root_cause=root,
                     open_runs=open_ids, affected=sorted(set((prev or {}).get('affected', [])) | set(open_ids)),
                     premium_at_risk=premium, oldest_min=round(max(ages), 1), tickets=tix[-6:],
                     owner=(st['recovery_owner'] if st['kind'] == 'exception'
                            else states[nxt[0]]['owner'] if root and root['kind'] == 'error' and nxt else st['owner']),
                     confidence=dict(score=round(conf, 2), level='high' if conf >= .8 else 'medium' if conf >= .55 else 'low'),
                     status=(prev or {}).get('status') if (prev or {}).get('status') in ('fix_deployed',) else 'open',
                     recheck=dict(escalation=bool(st.get('escalation_node')), every=st.get('next_best_sla') or st.get('sla_min'),
                                   basis=f'escalation node · SLA {st.get("sla_min")} min, then next-best {st.get("next_best_sla")} min'
                                         if st.get('escalation_node') else 'global analyst cadence'),
                     first_seen=(prev or {}).get('first_seen', round(now, 3)), last_seen=round(now, 3))
            p['class'] = p.pop('cls')
            if not prev:
                rec = ctx.decide(kind='problem', title=f'{pid}: {title}', subject=dict(type='problem', id=pid),
                                 summary=headline, reasoning=reasoning + [f'Hypothesis: {hypothesis}'], evidence=evidence,
                                 confidence=conf, alternatives=[dict(option=f'{t["dim"]} = {t["value"]}',
                                                                     why_not=f'lift only {t["lift"]}× / coverage {round(t["coverage"] * 100)}%')
                                                                for t in top[1:3]],
                                 policy=['A problem is a hypothesis until recovery or a fix is verified by source evidence.'],
                                 outcome='open')
                p['decision'] = rec['id']
            else:
                p['decision'] = prev.get('decision')
            out_problems.append(p)

    seen = {p['id'] for p in out_problems}
    for pid, p in problems.items():
        affected = [runs[i] for i in p.get('affected', []) if i in runs]
        open_now = [r['id'] for r in affected if r['state'] == p['state'] and r['status'] in ('active', 'exception')]
        recovered = [r['id'] for r in affected if r['state'] != p['state']]
        upd = dict(recovered_runs=recovered)
        if pid not in seen:
            upd['open_runs'] = open_now
            upd['premium_at_risk'] = sum(orders[i].premium for i in open_now)
        verified = p.get('fix_verified')
        if p.get('status') == 'fix_deployed' and not verified and p.get('segment'):
            dt = p['fix_deployed_t']
            sla = states[p['state']]['sla_min'] or 30
            ok = stuck = 0
            for r in runs.values():
                h = next((x for x in r['history'] if x['state'] == p['state'] and x['t'] >= dt), None)
                if not h:
                    continue
                d, _ = dims(r, orders[r['id']], errors, p['state'])
                if d.get(p['segment']['dim']) != p['segment']['value']:
                    continue
                nxt = next((x for x in r['history'] if x['t'] > h['t']), None)
                if nxt and nxt['t'] - h['t'] <= sla:
                    ok += 1
                elif r['state'] == p['state'] and r['overdue']:
                    stuck += 1
            upd['post_deploy'] = dict(ok=ok, stuck=stuck)
            if ok >= 3 and stuck == 0:
                upd['fix_verified'] = True
                verified = True
                rec = ctx.decide(kind='verification', title=f'{pid}: fix verified in production',
                                 subject=dict(type='problem', id=pid),
                                 summary=f'{ok} new {p["segment"]["text"]} runs passed “{p["state_label"]}” within SLA after the deploy; none stuck.',
                                 reasoning=['Post-deploy cohort: runs in the same segment entering the same state after the release.',
                                            'Success = next state proven by its system of record within the state SLA.'],
                                 evidence=[dict(type='cohort', label=f'{ok} healthy / {stuck} stuck', ref=f'since t={dt:.0f}')],
                                 confidence=0.9, policy=['A merged PR is not proof; customer-level evidence is.'], outcome='verified')
                upd['verify_decision'] = rec['id']
        needs_fix = p['class'] == 'code_defect'
        if not open_now and pid not in seen and (not needs_fix or verified):
            if p.get('status') != 'resolved':
                upd.update(status='resolved', resolved_t=round(now, 3),
                           why='all affected customers recovered with source evidence' + (' and the fix is verified' if needs_fix else ''))
        elif p.get('status') == 'resolved' and (open_now or pid in seen):
            upd.update(status='open', why='new stuck runs matched this signature')
        updates[pid] = upd
    return dict(problems=out_problems, updates=updates)
