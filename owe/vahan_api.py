"""HTTP API for the Vahan upload recovery page (/api/vahan/...). Thin: every guard lives in domains/auto/vahan_recovery.py.

Live recovery needs, all server-side: OWE_VAHAN_RECOVERY_LIVE=1, a run planned from BigQuery, the batch digest the person
saw, an approver name, and the typed confirmation `RECOVER <n>`. The page cannot bypass any of them.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from urllib.parse import urlparse

from domains.auto import vahan_recovery as vr
from domains.auto import vahan_sim

_running: set[str] = set()
_lock = threading.Lock()


def _send(h, body, code=200):
    data = json.dumps(body).encode()
    h.send_response(code)
    h.send_header('Content-Type', 'application/json')
    h.send_header('Content-Length', str(len(data)))
    h.end_headers()
    h.wfile.write(data)
    return True


def _decide(engine, actor, **rec):
    """Record a step in the platform's Decision ledger (same fields the other agents write)."""
    if engine is None:
        return
    base = dict(subject=None, reasoning=[], evidence=[], confidence=None, alternatives=[], policy=[], outcome=None, tool_calls=[])
    with engine.lock:
        engine.ledger.human(engine.now, actor, **{**base, **rec})
        engine._dirty = True


def state():
    from owe.discovery.config import settings
    return dict(cap=vr.MAX_POLICIES, window_days=vr.MAX_FAILURE_AGE_DAYS, runs=vr.list_runs(),
                live_enabled=os.environ.get('OWE_VAHAN_RECOVERY_LIVE') == '1',
                status_host=os.environ.get('OWE_VAHAN_STATUS_HOST') or vr.PROD_STATUS_HOST, recovery_host=vr.PROD_RECOVERY_HOST,
                bigquery_live=not settings.demo)


def plan(source, engine=None):
    if source == 'simulation':
        policies = [f'SIM2026{i:04d}/00' for i in range(1, 9)]
        run_id = 'SIM-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        out = vr.plan(vahan_sim.replay_rows(policies), run_id=run_id, source='simulation')
    elif source == 'bigquery':
        from owe.discovery.config import settings
        if settings.demo:
            raise vr.Refused('Live BigQuery is not connected (demo mode). Check the service-account key and Status → Connections.')
        out = vr.plan(vr._bigquery_rows(), source='bigquery')
    else:
        raise vr.Refused("source must be 'simulation' or 'bigquery'")
    view = vr.view(out[0])
    st, p = view['plan']['stats'], view['plan']
    label = 'SIMULATION · synthetic policies' if source == 'simulation' else vr.candidates_sql().split('`')[1]
    subject = dict(type='run', id=p['run_id'])
    _decide(engine, 'Vahan recovery · Analyst', kind='analysis', title=f"Found {st['eligible']} eligible failed Vahan uploads",
            subject=subject, summary=f"{st['eligible']} of {st['rows_read']} failed uploads in the last {st['window_days']} days are eligible; {st['rejected']} rejected.",
            reasoning=[f'{n} × {why}' for why, n in st['rejected_reasons'].items()] or ['No rejections.'],
            evidence=[dict(type='table', label=label, ref=p['run_id'])], confidence=0.9, outcome='analysed',
            policy=[f"Only latest status FAILURE within {st['window_days']} days, no newer policy version, not UPLOADED elsewhere."])
    _decide(engine, 'Vahan recovery · Supervisor', kind='assignment', title=f"Assigned {len(p['tasks'])} policies to the Doer",
            subject=subject, summary=f"Cap {vr.MAX_POLICIES} enforced in code; {p['overflow']} eligible left untouched. Batch digest {p['digest']}.",
            reasoning=['One task per policy, playbook redrive_vahan_iib_upload, one attempt each.'],
            evidence=[dict(type='task', label=t['id'], ref=t['policy_ref']) for t in p['tasks']], confidence=0.95, outcome='assigned',
            policy=['Nothing is sent until a person approves this exact batch.'])
    return view


def _work(run_id, digest, approver, source, engine=None):
    stop = lambda: None
    try:
        if source == 'simulation':
            tasks = json.loads((vr.RUNS / run_id / 'tasks.private.json').read_text())
            transport, stop = vahan_sim.start_services([t['policy_number'] for t in tasks])
            vr.execute(run_id, digest, transport, approver=approver, simulated=True, interval=0.5, polls=4)
        else:
            vr.execute(run_id, digest, vr.live_transport(), approver=approver, simulated=False, polls=4, interval=5.0)
    except Exception as exc:   # surface in the tracker instead of dying silently
        d = vr.RUNS / run_id
        try:
            t = json.loads((d / 'tracker.json').read_text())
            t.update(running=False, complete=False, error=str(exc)[:300])
            vr.write_tracker(d, t)
        except (OSError, ValueError):
            pass
    finally:
        stop()
        with _lock:
            _running.discard(run_id)
        try:
            t = json.loads((vr.RUNS / run_id / 'tracker.json').read_text())
            _decide(engine, 'Vahan recovery · Doer', kind='action', title=f"Re-drove {t['assigned']} Vahan uploads: {t['verified']} verified",
                    subject=dict(type='run', id=run_id), outcome='verified' if t['complete'] else 'needs_attention',
                    summary=('SIMULATION · ' if t['simulated'] else '') + f"{t['verified']} of {t['assigned']} policies confirmed by a later status read.",
                    reasoning=['Each policy: status read (must be FAILURE) → one recovery request → status re-read.',
                               'A recovery request is a receipt, not proof. Only SUCCESS or UPLOADED counts as verified.'],
                    evidence=[dict(type='receipt', label=r['task'], ref=f"{r['policy_ref']} · {r['outcome']}") for r in t['rows']],
                    confidence=0.9, policy=['Hard cap of 5 policies.', 'One attempt per idempotency key.'])
        except (OSError, ValueError, KeyError):
            pass


def execute(b, engine=None):
    run_id, digest, approver = str(b.get('run_id') or ''), str(b.get('digest') or ''), str(b.get('approver') or '').strip()
    if not run_id.replace('-', '').replace('T', '').replace('Z', '').isalnum() or not (vr.RUNS / run_id).is_dir():
        raise vr.Refused('Unknown run.')
    meta = vr.view(run_id)
    if not approver:
        raise vr.Refused('Enter the name of the person approving this batch.')
    tasks = json.loads((vr.RUNS / run_id / 'tasks.private.json').read_text())
    if digest != vr.plan_digest(tasks) or digest != meta['plan']['digest']:       # checked here, before anything starts
        raise vr.Refused('The approval digest does not match this batch. Review the batch and approve again.')
    source, assigned = meta['plan']['source'], meta['tracker']['assigned']
    if source == 'bigquery':
        if b.get('confirm') != f'RECOVER {assigned}':
            raise vr.Refused(f'Type RECOVER {assigned} to confirm that {assigned} production policies will be re-driven.')
        vr.live_transport()                # raises unless live recovery is switched on
    ledger = vr.RUNS / run_id / 'ledger.jsonl'
    with _lock:
        if run_id in _running or ledger.exists() or meta['tracker'].get('running'):
            raise vr.Refused('This run has already been executed. Plan a new run.')
        _running.add(run_id)
    _decide(engine, approver, kind='approval', title=f'Approved Vahan recovery of {assigned} policies', subject=dict(type='run', id=run_id),
            summary=f'Approved batch digest {digest}.' + (' SIMULATION.' if source == 'simulation' else ' LIVE: production recovery requests.'),
            reasoning=['Approval is bound to this exact batch; any change invalidates it.'], outcome='approved',
            policy=['Human approval before any recovery request.'])
    threading.Thread(target=_work, args=(run_id, digest, approver, source, engine), daemon=True).start()
    return dict(started=True, run_id=run_id)


def preflight(b):
    """Read-only status check of the planned policies. For live runs it needs live mode switched on."""
    run_id = str(b.get('run_id') or '')
    if '..' in run_id or not (vr.RUNS / run_id / 'tasks.private.json').is_file():
        raise vr.Refused('Unknown run.')
    tasks = json.loads((vr.RUNS / run_id / 'tasks.private.json').read_text())
    source = vr.view(run_id)['plan']['source']
    if source == 'simulation':
        transport, stop = vahan_sim.start_services([t['policy_number'] for t in tasks])
    else:
        transport, stop = vr.live_transport(), (lambda: None)
    try:
        rows = vr.preflight(tasks, transport)
    finally:
        stop()
    return dict(run_id=run_id, source=source, rows=rows, all_failure=all(r['status'] == 'FAILURE' for r in rows))


def handle(h, method: str) -> bool:
    path = urlparse(h.path).path.rstrip('/')
    if not path.startswith('/api/vahan'):
        return False
    try:
        if method == 'GET' and path == '/api/vahan/state':
            return _send(h, state())
        if method == 'GET' and path.startswith('/api/vahan/run/'):
            run_id = path.rsplit('/', 1)[1]
            if not (vr.RUNS / run_id / 'tracker.json').is_file() or '..' in run_id:
                return _send(h, dict(error='Unknown run.'), 404)
            return _send(h, vr.view(run_id))
        if method == 'POST':
            n = int(h.headers.get('Content-Length') or 0)
            b = json.loads(h.rfile.read(n) or b'{}') if n else {}
            if path == '/api/vahan/plan':
                return _send(h, plan(b.get('source'), getattr(type(h), 'engine', None)))
            if path == '/api/vahan/preflight':
                return _send(h, preflight(b))
            if path == '/api/vahan/execute':
                return _send(h, execute(b, getattr(type(h), 'engine', None)))
        return _send(h, dict(error='Unknown endpoint'), 404)
    except vr.Refused as exc:
        return _send(h, dict(error=str(exc)), 400)
    except (KeyError, ValueError) as exc:
        return _send(h, dict(error=f'Bad request: {exc}'), 400)
