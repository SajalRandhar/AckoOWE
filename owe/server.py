"""OWE HTTP server: JSON API + single-page console. Standard library only.

    python3 -m owe.server [--port 8776] [--state .owe/studio] [--fresh]
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import sqlite3
import statistics
import threading
from collections import Counter
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from analyst_agent.monitor import store as analyst_store
from owe import vahan_api
from owe.discovery import api as dx
from owe.journey_approval import journey_digest
from owe.engine import EPOCH_LABEL, Engine
from owe.skills.publisher.agent import activation_errors

STATIC = Path(__file__).parent / 'static'
HLD = [
    dict(lane='Design and publish', box='Brief', skill='brief', text='Structure the reported problem for Source Discovery'),
    dict(lane='Design and publish', box='Source discovery', skill='source-discovery', text='Ask OWE → Brief → GBQ, events, GitHub → Source Atlas'),
    dict(lane='Design and publish', box='Journey Mapping Agent', skill='journey-mapping', text='Draft states, SLAs, owners and evidence'),
    dict(lane='Design and publish', box='Journey Manager (human)', skill=None, human=True, text='Save and approve every node, then approve the saved journey.'),
    dict(lane='Design and publish', box='Publisher', skill='publisher', text='Compile and activate the approved graph'),
    dict(lane='Monitor and recover', box='Source events', skill=None, text='Checkout, payments and policy issuance'),
    dict(lane='Monitor and recover', box='State machine', skill=None, text='Record proven states and run SLA timers'),
    dict(lane='Monitor and recover', box='Analyst Agent', skill='analyst', text='Track case SLAs, prepare Supervisor handoffs and diagnose stuck cohorts'),
    dict(lane='Monitor and recover', box='Supervision Agent', skill='supervision', text='Assign recovery, track SLA, escalate until resolved'),
    dict(lane='Monitor and recover', box='Doer Agent', skill='doer', text='Run an allowed action within the recovery SLA'),
    dict(lane='Monitor and recover', box='Human Specialist', skill=None, human=True, text='Receive an alert and act within the recovery SLA'),
    dict(lane='Fix and prove', box='Code-Fix Agent', skill='code-fix', text='Learn the fix from Git, prove it with tests'),
    dict(lane='Fix and prove', box='Engineer (human)', skill=None, human=True, text='Review diff and evidence, approve launch'),
    dict(lane='Fix and prove', box='Release', skill='release', text='Merge and deploy; Analyst verifies the cohort'),
]


def _rubric():
    from owe.guardrail_rubric import catalogue
    return catalogue()


class Views:
    def __init__(self, engine: Engine):
        self.e = engine

    def summary(self):
        e = self.e
        v = e.active_version()
        runs = list(e.runs.values())
        att = e.attention_runs()
        orders = e.world.orders
        recent = [r for r in runs if e.now - r['started'] <= 360]
        done = [r for r in recent if r['status'] == 'completed']
        paid_ended = [r for r in recent if any('captured' in h['state'] for h in r['history']) and e.now - r['started'] > 60]
        ok_paid = [r for r in paid_ended if r['status'] == 'completed']
        rec_times = [a['verified_t'] - a['created_t'] for a in e.assignments.values() if a['status'] == 'verified']
        auto = sum(1 for a in e.assignments.values() if a['status'] == 'verified' and a['executor'] == 'doer')
        human = sum(1 for a in e.assignments.values() if a['status'] == 'verified' and a['executor'] == 'human')
        inbox = [a for a in e.assignments.values() if a['executor'] == 'human' and a['status'] in ('open', 'escalated')]
        approvals = [a for a in e.assignments.values() if a['status'] == 'awaiting_approval']
        buckets = sorted(e.series)[-32:]
        return dict(
            t=e.now, epoch=EPOCH_LABEL, paused=e.paused, speed=e.settings['speed'],
            journey=dict(name=e.journey['name'], intent=e.journey['intent'], active=v['id'] if v else None,
                         draft=(e.journey['draft'] or {}).get('status'), draft_name=(e.journey['draft'] or {}).get('journey_name'), hash=v['hash'] if v else None),
            deploy=e.deploys[-1], repo=str(e.repo),
            kpi=dict(in_flight=sum(1 for r in runs if r['status'] in ('active', 'exception')),
                     attention=len(att), overdue=sum(1 for r in att if r['overdue']),
                     premium_at_risk=sum(orders[r['id']].premium for r in att),
                     completed_6h=len(done), promise_kept=round(100 * len(ok_paid) / len(paid_ended), 1) if paid_ended else None,
                     auto_recovered=auto, human_recovered=human,
                     automation_rate=round(100 * auto / (auto + human), 1) if auto + human else None,
                     median_recovery=round(statistics.median(rec_times), 1) if rec_times else None,
                     problems_open=sum(1 for p in e.problems.values() if p['status'] != 'resolved'),
                     fixes_ready=sum(1 for f in e.fixes.values() if f['status'] == 'ready_for_review'),
                     inbox=len(inbox), approvals=len(approvals),
                     escalated=sum(1 for a in inbox if a['level'] > 0),
                     tickets=sum(1 for r in att if orders[r['id']].ticket),
                     events=len(e.world.events), customers=len(orders)),
            series=[dict(b=b, **{k: e.series[b].get(k, 0) for k in ('started', 'completed', 'breached', 'recovered')}) for b in buckets],
            feed=e.feed[-60:][::-1],
            problems=sorted([self.problem_card(p) for p in e.problems.values()], key=lambda p: (p['status'] == 'resolved', -p['open'])),
        )

    def problem_card(self, p):
        keep = ('comms', 'id', 'title', 'headline', 'state', 'state_label', 'class', 'segment', 'confidence', 'status', 'open_runs',
                'premium_at_risk', 'oldest_min', 'owner', 'fix', 'fix_verified', 'first_seen', 'resolved_t', 'decision')
        d = {k: p.get(k) for k in keep}
        d['open'] = len(p.get('open_runs', []))
        d['recovered'] = len(p.get('recovered_runs', []))
        d['affected'] = len(p.get('affected', []))
        d['tickets'] = len(p.get('tickets', []))
        f = self.e.fixes.get(p.get('fix'))
        d['fix_status'] = f['status'] if f else None
        d.pop('open_runs')
        return d

    def curl_previews(self, draft):
        """Read the operator's local commands for display in the current journey."""
        if not draft or draft.get('warehouse_evidence'):
            return {}
        try:
            path = self.e.dir.parent / 'verification-previews.json'
            entries = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}
        entry = entries.get(draft.get('journey_id')) if isinstance(entries, dict) else None
        if not isinstance(entry, dict):
            return {}
        previews = {}
        for kind, command in (('verification', entry), ('recovery', entry.get('recovery'))):
            fields = ('curl', 'scope')
            if not isinstance(command, dict) or not all(isinstance(command.get(field), str) for field in fields):
                continue
            if kind == 'recovery':
                states = command.get('states')
                if not isinstance(states, list) or not all(isinstance(state, str) for state in states):
                    continue
                fields += ('states',)
            previews[kind] = {field: command[field] for field in fields}
        return previews

    def journey(self):
        e = self.e
        v = e.active_version()
        live = Counter()
        overdue = Counter()
        flow = Counter()
        for r in e.runs.values():
            if r['status'] in ('active', 'exception'):
                live[r['state']] += 1
                if r['overdue'] or r['status'] == 'exception':
                    overdue[r['state']] += 1
            hs = [h['state'] for h in r['history']]
            for a, b in zip(hs, hs[1:]):
                flow[f'{a}→{b}'] += 1
        terminal = Counter(r['state'] for r in e.runs.values() if r['status'] in ('completed', 'closed'))
        draft = e.journey['draft']
        previews = self.curl_previews(draft)
        approval_failure = e.approval_failure(draft) if draft and draft['status'] == 'saved_draft' else None
        return dict(journey={k: e.journey[k] for k in ('id', 'name', 'intent', 'active')}, draft=draft,
                    verification_preview=previews.get('verification'), recovery_preview=previews.get('recovery'),
                    review_digest=journey_digest(draft) if draft else None,
                    approval_errors=approval_failure['errors'] if approval_failure else [],
                    activation_errors=activation_errors(draft) if draft and draft['status'] == 'approved' else [],
                    versions=[{k: x[k] for k in x if k != 'index'} for x in e.journey['versions']], active=v and {k: v[k] for k in v if k != 'index'},
                    live=dict(live), overdue=dict(overdue), flow=dict(flow), terminal=dict(terminal),
                    sources=self.sources(), repo=self.repo(), rubric=_rubric(),
                    review_checks=[dict(id=k, label=v) for k, v in e.REVIEW_CHECKS])

    def sources(self):
        e = self.e
        c = Counter(ev.table for ev in e.world.events)
        last = {}
        for ev in e.world.events:
            last[ev.table] = ev.t
        from owe.world import SOURCES
        return [dict(name=n, table=t, prefix=p, events=c.get(t, 0), last_t=last.get(t),
                     fresh=(e.now - last.get(t, -1e9)) < 15) for p, n, t in SOURCES]

    def repo(self):
        e = self.e
        fmt = '%H|%h|%an|%aI|%s'
        log = [dict(zip(('sha', 'short', 'author', 'date', 'subject'), ln.split('|', 4)))
               for ln in e._git('log', '--all', f'--format={fmt}', '-25').splitlines()]
        main = e._git('rev-parse', 'main').strip()
        branches = [b.strip('* ').strip() for b in e._git('branch', '--format=%(refname:short)').splitlines()]
        return dict(path=str(e.repo), name='ackotech/motor-checkout-service (demo mirror)', main=main,
                    deployed=e.runtime.sha, branches=branches, log=log)

    def run_detail(self, oid):
        e = self.e
        r = e.runs.get(oid)
        o = e.world.orders[oid]
        evs = [ev.__dict__ for ev in e.world.events if ev.order_id == oid]
        errs = [x for x in e.world.errors if x['order_id'] == oid]
        asg = [a for a in e.assignments.values() if a['run'] == oid]
        v = e.active_version()
        sla = v['index'][r['state']].get('sla_min') if r and v else None
        return dict(run=r, order=o.view(), events=evs, errors=errs, assignments=asg, sla=sla,
                    problem=self.problem_card(e.problems[r['problem']]) if r and r.get('problem') in e.problems else None)

    def runs(self, q):
        e = self.e
        items = list(e.runs.values())
        st, status, prob, text = q.get('state'), q.get('status'), q.get('problem'), (q.get('q') or '').lower()
        if st:
            items = [r for r in items if r['state'] == st]
        if prob:
            items = [r for r in items if r.get('problem') == prob or r['id'] in e.problems.get(prob, {}).get('affected', [])]
        if status == 'attention':
            items = [r for r in items if r['status'] in ('active', 'exception') and (r['overdue'] or r['status'] == 'exception')]
        elif status:
            items = [r for r in items if r['status'] == status]
        if text:
            items = [r for r in items if text in r['id'].lower() or text in e.world.orders[r['id']].customer.lower()]
        items.sort(key=lambda r: (-(r['overdue'] or r['status'] == 'exception'), r['entered']))
        out = []
        for r in items[:250]:
            o = e.world.orders[r['id']]
            out.append(dict(id=r['id'], state=r['state'], status=r['status'], overdue=r['overdue'], entered=r['entered'],
                            started=r['started'], problem=r.get('problem'), assignment=r.get('assignment'),
                            customer=o.customer, premium=o.premium, method=o.payment_method, add_ons=o.add_ons,
                            ticket=bool(o.ticket), steps=len(r['history'])))
        return dict(total=len(items), runs=out)

    def assignments(self):
        e = self.e
        out = []
        for a in sorted(e.assignments.values(), key=lambda a: -a['created_t'])[:400]:
            o = e.world.orders[a['run']]
            out.append({**{k: a[k] for k in a if k not in ('playbook',)}, 'steps': a['playbook'].get('steps', []),
                        'guards': a['playbook'].get('guards', []), 'customer': o.customer, 'premium': o.premium,
                        'phone': o.phone, 'ticket': o.ticket})
        return dict(assignments=out, notifications=e.notifications[-40:][::-1])

    def analyst_monitor(self):
        version = self.e.active_version() or {}
        policy = version.get('analyst_policy')
        if not policy:
            return dict(status='awaiting_policy')
        result = dict(status='awaiting_assessments', policy=policy, counts={}, checks=0, handoffs=0, examples=[])
        if not policy.get('fixture_only'):
            return {**result, 'status': 'external_worker'}
        path = self.e.dir / 'analyst_cases.sqlite3'
        if not path.is_file():
            return result
        with closing(analyst_store.connect(path.resolve().as_uri() + '?mode=ro')) as db:
            if db.execute('SELECT mode FROM database_mode').fetchone()['mode'] != 'fixture':
                return {**result, 'status': 'unavailable'}
            result.update(analyst_store.status(db, policy['journey_name'], policy['version']))
        if result['checks']:
            result['status'] = 'monitoring'
        return result

    def skill_detail(self, name):
        detail = self.e.skills[name].view(full=True)
        diagram = f'skill-diagrams/{name}.svg'
        if (STATIC / diagram).is_file():
            detail['workflow_diagram'] = '/' + diagram
        return detail

    def skills(self):
        e = self.e
        usage = Counter(d['skill'] for d in e.ledger.items)
        return dict(skills=[{**s.view(), 'decisions': usage.get(s.name, 0)} for s in e.skills.values()],
                    tools=e.toolkit.catalog(), hld=HLD)


class Handler(BaseHTTPRequestHandler):
    engine: Engine = None
    views: Views = None

    def log_message(self, *a):
        pass

    def _json(self, data, code=200):
        body = json.dumps(data, default=lambda o: getattr(o, '__dict__', str(o))).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get('Content-Length') or 0)
        return json.loads(self.rfile.read(n) or b'{}') if n else {}

    def do_GET(self):
        if vahan_api.handle(self, 'GET') or dx.handle(self, 'GET'):
            return
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        p = u.path.rstrip('/') or '/'
        e, v = self.engine, self.views
        try:
            with e.lock:
                if p == '/api/summary':
                    return self._json(v.summary())
                if p == '/api/journey':
                    return self._json(v.journey())
                if p == '/api/guardrails':
                    from owe.guardrail_rubric import catalogue
                    return self._json({**catalogue(), 'review_checks': [dict(id=k, label=v) for k, v in e.REVIEW_CHECKS]})
                if p == '/api/journey/analyst-policy':
                    version = next((v for v in e.journey['versions'] if v['id'] == q.get('version', e.journey['active'])), {})
                    policy = version.get('analyst_policy')
                    if policy is None:
                        return self._json(dict(error='No published Analyst policy for this version.'), 404)
                    return self._json(policy)
                if p == '/api/journeybook':
                    return self._json([x for x in e.journeybook])
                if p == '/api/problems':
                    return self._json([v.problem_card(x) for x in e.problems.values()])
                if p.startswith('/api/problems/'):
                    pr = dict(e.problems[p.split('/')[-1]])
                    pr['runs'] = v.runs({'problem': pr['id']})['runs'][:60]
                    pr['decision_record'] = e.ledger.get(pr.get('decision'))
                    pr['fix_detail'] = e.fixes.get(pr.get('fix'))
                    pr['assignments'] = Counter((a['executor'], a['status']) for a in e.assignments.values() if a['problem'] == pr['id']).most_common()
                    return self._json(pr)
                if p == '/api/runs':
                    return self._json(v.runs(q))
                if p.startswith('/api/runs/'):
                    return self._json(v.run_detail(p.split('/')[-1]))
                if p == '/api/assignments':
                    return self._json(v.assignments())
                if p == '/api/fixes':
                    return self._json(sorted(e.fixes.values(), key=lambda f: f['id']))
                if p == '/api/ledger':
                    items = e.ledger.items
                    for k in ('skill', 'kind'):
                        if q.get(k):
                            items = [d for d in items if d[k] == q[k]]
                    if q.get('subject'):
                        items = [d for d in items if (d.get('subject') or {}).get('id') == q['subject']]
                    return self._json(dict(total=len(items), items=items[-200:][::-1]))
                if p.startswith('/api/ledger/'):
                    return self._json(e.ledger.get(p.split('/')[-1]))
                if p == '/api/analyst/monitor':
                    try:
                        return self._json(v.analyst_monitor())
                    except sqlite3.Error:
                        return self._json(dict(error='Analyst case history is unavailable.'), 503)
                if p == '/api/skills':
                    return self._json(v.skills())
                if p.startswith('/api/skills/'):
                    return self._json(v.skill_detail(p.split('/')[-1]))
                if p == '/api/settings':
                    return self._json(e.settings)
                if p == '/api/repo':
                    return self._json(v.repo())
        except KeyError as exc:
            return self._json(dict(error=f'Not found: {exc}'), 404)
        if p.startswith('/api/'):
            return self._json(dict(error='Unknown endpoint'), 404)
        f = (STATIC / ('index.html' if p == '/' else p.lstrip('/'))).resolve()
        if not str(f).startswith(str(STATIC.resolve())) or not f.is_file():
            f = STATIC / 'index.html'
        data = f.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', mimetypes.guess_type(str(f))[0] or 'application/octet-stream')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if vahan_api.handle(self, 'POST') or dx.handle(self, 'POST'):
            return
        p = urlparse(self.path).path.rstrip('/')
        e = self.engine
        b = self._body()
        try:
            if p == '/api/journey/discover':
                return self._json(e.discover(b.get('intent')))
            if p == '/api/journey/rebuild-vahan':
                return self._json(e.rebuild_vahan(b['journeybook_id']))
            if p == '/api/journey/edit':
                return self._json(e.edit_draft(b['state'], b['changes'], b.get('who')))
            if p == '/api/journey/node/save':
                return self._json(e.save_node(b['state']))
            if p == '/api/journey/save':
                return self._json(e.save_journey(b.get('analyst_monitor'), b.get('expected_digest')))
            if p == '/api/journey/node/approve':
                return self._json(e.approve_node(b['state'], b.get('who'), b.get('note', ''), b.get('checks')))
            if p == '/api/journey/approve':
                return self._json(e.approve(b.get('who'), b.get('note', '')))
            if p == '/api/journey/publish':
                return self._json(e.publish())
            if p.startswith('/api/assignments/') and p.endswith('/complete'):
                return self._json(e.human_complete(p.split('/')[-2], b.get('who'), b.get('note', '')))
            if p.startswith('/api/assignments/') and p.endswith('/approve'):
                return self._json(e.approve_action(p.split('/')[-2], b.get('who')))
            if p.startswith('/api/problems/') and p.endswith('/comms'):
                return self._json(e.sign_off_comms(p.split('/')[-2], b.get('approve', True), b.get('who'), b.get('text')))
            if p.startswith('/api/problems/') and p.endswith('/fix'):
                return self._json(e.propose_fix(p.split('/')[-2]))
            if p.startswith('/api/fixes/') and p.endswith('/launch'):
                return self._json(e.launch_fix(p.split('/')[-2], b.get('who'), b.get('note', '')))
            if p.startswith('/api/fixes/') and p.endswith('/reject'):
                return self._json(e.reject_fix(p.split('/')[-2], b.get('who'), b.get('note', '')))
            if p == '/api/analyst/run':
                with e.lock:
                    e.analyse(force=True)
                    e.supervise()
                    e.do()
                return self._json(dict(ok=True))
            if p == '/api/settings':
                with e.lock:
                    for k, val in b.items():
                        if k in e.settings:
                            e.settings[k] = val
                    e.log('settings', f'Settings updated: {", ".join(b)}.')
                return self._json(e.settings)
            if p == '/api/clock':
                with e.lock:
                    act = b.get('action')
                    if act == 'pause':
                        e.paused = True
                    elif act == 'play':
                        e.paused = False
                    elif act == 'speed':
                        e.settings['speed'] = float(b['value'])
                    elif act == 'forward':
                        e.fast_forward(float(b.get('minutes', 30)))
                return self._json(dict(paused=e.paused, t=e.now, speed=e.settings['speed']))
            if p == '/api/reset':
                Handler.reset(bool(b.get('confirm')))
                return self._json(dict(ok=True))
            if p == '/api/events':  # external source ingest: {order_id, name, source, t?}
                return self._json(dict(error='Live ingest is disabled in demo mode; see docs/OWE_PLATFORM.md'), 400)
        except (KeyError, ValueError, PermissionError) as exc:
            return self._json(dict(error=str(exc)), 400)
        return self._json(dict(error='Unknown endpoint'), 404)

    @classmethod
    def reset(cls, confirm):
        if not confirm:
            raise ValueError('confirm required')
        old = cls.engine
        old.stop()
        new = Engine(old.dir, fresh=True)
        new.start()
        dx.register_tools(new.toolkit)
        cls.engine, cls.views = new, Views(new)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8776)
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--state', default='.owe/studio')
    ap.add_argument('--fresh', action='store_true')
    a = ap.parse_args()
    engine = Engine(Path(a.state), fresh=a.fresh)
    engine.start()
    dx.boot(engine)
    Handler.engine, Handler.views = engine, Views(engine)
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f'OWE is running at http://{a.host}:{a.port}  (state: {a.state})', flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        Handler.engine.stop()


if __name__ == '__main__':
    main()
