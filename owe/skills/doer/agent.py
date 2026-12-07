"""Doer Agent: run an allowed, idempotent action inside the recovery SLA and keep receipts."""
from __future__ import annotations

from collections import defaultdict


def run(ctx):
    assignments, runs = ctx.tool('assignments.read'), ctx.tool('runs.read')
    journey = ctx.tool('journey.read')
    version = next(v for v in journey['versions'] if v['id'] == journey['active'])
    used = {r['idempotency_key'] for a in assignments.values() for r in a.get('receipts', [])}
    update, log, done = {}, [], defaultdict(list)
    for aid in ctx.input['assignments']:
        a = assignments[aid]
        r = runs[a['run']]
        play = a['playbook']
        checks, ok = [], True
        if r['state'] != a['state']:
            update[aid] = dict(status='cancelled', cancelled_reason='Run already advanced.')
            continue
        proof = next((h for h in r['history'] if h['state'] == a['state']), None)
        expected = version['index'][a['state']]['source']['name']
        checks.append((f'“{a["state_label"]}” proven by {expected}', bool(proof and proof['source'] == expected)))
        downstream = {e['to'] for e in version['edges'] if e['from'] == a['state']}
        checks.append(('no downstream state already reached', not any(h['state'] in downstream for h in r['history'])))
        key = f'{a["run"]}:{a["action"]}:{a["attempt"]}'
        checks.append((f'idempotency key {key} unused', key not in used))
        ok = all(c[1] for c in checks)
        if not ok or not play.get('topic'):
            failed = [c[0] for c in checks if not c[1]] or ['no executable command in playbook']
            update[aid] = dict(status='failed', failed_t=round(ctx.now, 3),
                               history=a['history'] + [dict(t=round(ctx.now, 3), what='Guard failed: ' + '; '.join(failed))])
            log.append(dict(text=f'Doer refused {a["action"]} for {a["run"]}: {"; ".join(failed)}.', ref=aid))
            continue
        receipt = ctx.tool('service.republish', play['topic'], a['run'], key)
        used.add(key)
        update[aid] = dict(status='awaiting_proof', receipts=a['receipts'] + [receipt], acted_t=round(ctx.now, 3),
                           history=a['history'] + [dict(t=round(ctx.now, 3),
                                                        what=f'Sent {play["topic"]} (receipt {receipt["receipt"]}). Receipt is not proof — waiting for source evidence.')])
        done[(a['problem'], a['action'], play['title'], play['topic'])].append((aid, a['run'], checks))
    for (pid, action, title, topic), items in done.items():
        rec = ctx.decide(kind='action', title=f'{title} × {len(items)}',
                         subject=dict(type='problem', id=pid) if pid else dict(type='run', id=items[0][1]),
                         summary=f'Sent {topic} for {", ".join(i[1] for i in items[:5])}{"…" if len(items) > 5 else ""}. Waiting for fresh source evidence.',
                         reasoning=[f'Guard passed: {c[0]}' for c in items[0][2]] +
                                   ['Action receipts are recorded but do not advance the run.'],
                         evidence=[dict(type='receipt', label=i[0], ref=i[1]) for i in items[:6]],
                         confidence=0.9, policy=['Only actions listed in playbooks.json with executor=doer may run.',
                                                 'One attempt per idempotency key.'], outcome='awaiting_proof')
        for aid, _, _ in items:
            update[aid]['decision_action'] = rec['id']
        log.append(dict(text=f'Doer ran “{title}” for {len(items)} customer(s); awaiting proof.', ref=pid))
    return dict(update=update, log=log)
