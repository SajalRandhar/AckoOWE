"""Vahan IIB upload recovery: Analyst -> Supervisor -> human approval -> Doer -> verification, for at most 5 policies.

Permissions, the cap, approval, idempotency and audit are enforced here in code, not in prompts.
  * Analyst   picks policies whose latest recorded upload status is FAILURE and that have no review flag.
  * Supervisor creates one task per policy (never more than MAX_POLICIES) and a content digest of the batch.
  * Approval  a person approves that exact digest; any change to the batch invalidates it.
  * Doer      per policy: read status (must be FAILURE) -> one recovery POST -> re-read status. A POST is a receipt, not proof.
  * Verified  only a later status read of SUCCESS or UPLOADED (project owner, 8 Dec 2026) counts as recovered.
Live calls need OWE_VAHAN_RECOVERY_LIVE=1 and only reach the two allow-listed hosts. `simulate` uses synthetic policies
and local stand-in services and is labelled as a simulation everywhere.
"""
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from html import escape
from pathlib import Path

MAX_POLICIES = 5
STATUS_PATH = '/api/v2/policies/policy-event-status'
RECOVERY_PATH = '/api/v1/post-policy/upload/iib'
PROD_RECOVERY_HOST = 'maverick-prod.live.acko.com'
PROD_STATUS_HOST = 'auto-policy-prod.internal.live.acko.com'   # from the supplied runbook; OWE_VAHAN_STATUS_HOST overrides
CONFIRMED = frozenset({'SUCCESS', 'UPLOADED'})
POLICY = re.compile(r'[A-Za-z0-9]+/\d+')
PLAYBOOK = 'redrive_vahan_iib_upload'
RUNS = Path(__file__).resolve().parents[2] / '.owe' / 'vahan_recovery'


class Refused(Exception):
    """A guard refused the action. The message is shown in the tracker."""


def ref(policy_number):
    return hashlib.sha256(policy_number.encode()).hexdigest()[:12]


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def attempts_file():
    """Persistent record of every policy ever sent to the Doer in a live run. Never reset by a new plan."""
    return RUNS / 'attempted.jsonl'


def attempted_refs():
    path = attempts_file()
    if not path.exists():
        return set()
    return {json.loads(line)['policy_ref'] for line in path.read_text().splitlines() if line.strip()}


# ------------------------------------------------------------------ Analyst
MAX_FAILURE_AGE_DAYS = 7      # only fresh failures; the warehouse holds failures back to 2020 that must never be re-driven


def _when(value):
    """A BigQuery or ISO timestamp as an aware datetime, or None."""
    try:
        if isinstance(value, (int, float)) or re.fullmatch(r'\d+(\.\d+)?(E\d+)?', str(value), re.I):
            return datetime.fromtimestamp(float(value), timezone.utc)
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (ValueError, OSError):
        return None


def analyst(rows, *, now=None, max_age_days=MAX_FAILURE_AGE_DAYS, exclude=frozenset()):
    """Eligible = latest status exactly FAILURE within max_age_days, no newer version, not UPLOADED on another
    endpoint. One per policy, longest-stuck first."""
    now = now or datetime.now(timezone.utc)
    eligible, rejected, seen = [], [], set()
    for row in sorted(rows, key=lambda r: (str(r.get('latest_status_at_utc')), str(r.get('policy_number')))):
        number = str(row.get('policy_number') or '').strip()
        why = None
        if not POLICY.fullmatch(number):
            why = 'policy number is not a full versioned number'
        elif ref(number) in exclude:
            why = 'already attempted in an earlier run (never repeated)'
        elif row.get('latest_status') != 'FAILURE':
            why = f"latest status is {row.get('latest_status')}, not FAILURE"
        elif row.get('newer_policy_version_seen'):
            why = 'a newer policy version exists'
        elif row.get('uploaded_on_an_endpoint'):
            why = 'already UPLOADED on another endpoint'
        elif not (_when(row.get('latest_status_at_utc')) and
                  0 <= (now - _when(row.get('latest_status_at_utc'))).total_seconds() <= max_age_days * 86400):
            why = f'the failure is not within the last {max_age_days} days'
        elif number in seen:
            why = 'already flagged on another endpoint'
        if why:
            rejected.append(dict(policy_ref=ref(number) if number else None, reason=why))
            continue
        seen.add(number)
        eligible.append(dict(policy_number=number, endpoint=row.get('upload_endpoint'),
                             failed_at=str(row.get('latest_status_at_utc'))))
    return eligible, rejected


# ------------------------------------------------------------------ Supervisor
def supervise(eligible, *, sla_minutes=10):
    """One task per policy, never more than MAX_POLICIES. The rest stay untouched (overflow)."""
    tasks = [dict(id=f'T-{i + 1:03d}', policy_number=c['policy_number'], policy_ref=ref(c['policy_number']),
                  endpoint=c['endpoint'], failed_at=c['failed_at'], assignee='Doer Agent', playbook=PLAYBOOK,
                  max_attempts=1, sla_minutes=sla_minutes, status='assigned')
             for i, c in enumerate(eligible[:MAX_POLICIES])]
    return tasks, len(eligible) - len(tasks)


def plan_digest(tasks):
    """Content-bound approval: the exact policies, playbook and cap."""
    body = json.dumps([sorted(t['policy_ref'] for t in tasks), PLAYBOOK, MAX_POLICIES])
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def approve(tasks, by):
    return dict(digest=plan_digest(tasks), approved_by=by, approved_at=_now(), policies=len(tasks))


# ------------------------------------------------------------------ transport
class HttpTransport:
    """The only code that talks to the two services. Hosts are allow-listed; nothing else can be called."""

    def __init__(self, status_base, recovery_base, allowed, source_id='agent-postman', timeout=10):
        self.status_base, self.recovery_base = status_base.rstrip('/'), recovery_base.rstrip('/')
        self.allowed, self.source_id, self.timeout = set(allowed), source_id, timeout

    def _check(self, base):
        host = base.split('://', 1)[-1]
        if host not in self.allowed:
            raise Refused(f'host {host} is not on the recovery allow-list')

    def _open(self, req):
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.status, r.read(1 << 20).decode(errors='replace')
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(1 << 16).decode(errors='replace')
        except (urllib.error.URLError, TimeoutError) as exc:
            raise Refused(f'service unreachable ({exc.__class__.__name__})') from None

    def status(self, policy_number, request_id):
        self._check(self.status_base)
        query = urllib.request.quote(policy_number, safe='')
        req = urllib.request.Request(f'{self.status_base}{STATUS_PATH}?policyNumber={query}',
                                     headers={'X-SOURCE-ID': self.source_id, 'X-REQUEST-ID': request_id})
        code, body = self._open(req)
        try:
            return code, json.loads(body)
        except ValueError:
            return code, None

    def recover(self, policy_number):
        self._check(self.recovery_base)
        req = urllib.request.Request(f'{self.recovery_base}{RECOVERY_PATH}', method='POST',
                                     data=json.dumps({'policy_number': policy_number}).encode(),
                                     headers={'X-SOURCE-ID': self.source_id, 'Content-Type': 'application/json'})
        return self._open(req)


class WarehouseFallbackTransport:
    """Status reads from the BigQuery upload-status table when the internal status API is unreachable from this
    machine. The recovery request is still the README POST, sent by the wrapped HTTP transport only."""

    def __init__(self, http):
        self.http, self.allowed = http, http.allowed
        self.status_source = None

    def status(self, policy_number, request_id):
        try:
            out = self.http.status(policy_number, request_id)
            self.status_source = 'status API'
            return out
        except Refused:
            pass
        if not re.fullmatch(r'[A-Za-z0-9/_.-]{3,64}', policy_number or ''):
            raise Refused('unexpected policy number format')
        from domains.auto.vahan_attempts import UPLOAD_STATUS_TABLE as default_table
        from owe.discovery.connectors.bigquery import Warehouse
        from owe.discovery.guards import Denied
        table = os.environ.get('OWE_VAHAN_UPLOAD_TABLE') or default_table
        sql = (f"SELECT status FROM `{table}` WHERE TRIM(policy_number) = '{policy_number}' "
               f"ORDER BY COALESCE(last_updated_on, created_on) DESC LIMIT 1")
        try:
            rows = Warehouse()._run('vahan_status', sql, scans_data=True).rows
        except Denied as exc:
            raise Refused(f'status API unreachable and BigQuery unavailable: {exc}') from None
        self.status_source = 'BigQuery'
        status = str(rows[0].get('status')).strip().upper() if rows else None
        return 200, {'iib_status': {'policy_number': policy_number, 'status': status}}

    def recover(self, policy_number):
        return self.http.recover(policy_number)


def live_transport():
    if os.environ.get('OWE_VAHAN_RECOVERY_LIVE') != '1':
        raise Refused('Live recovery is off. Set OWE_VAHAN_RECOVERY_LIVE=1 to allow production calls.')
    host = os.environ.get('OWE_VAHAN_STATUS_HOST') or PROD_STATUS_HOST
    if not re.fullmatch(r'[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+', host):
        raise Refused('Set OWE_VAHAN_STATUS_HOST to the approved Auto Policy hostname.')
    return WarehouseFallbackTransport(HttpTransport(f'https://{host}', f'https://{PROD_RECOVERY_HOST}', {host, PROD_RECOVERY_HOST},
                                                    source_id=os.environ.get('OWE_VAHAN_SOURCE_ID', 'agent-postman')))


def status_of(body, policy_number):
    """The IIB status for exactly this policy version, or None. Accepts the `iib_status` shape the Analyst adapter uses,
    also under a `data` wrapper or at the top level; the policy number must match exactly."""
    if not isinstance(body, dict):
        return None
    for holder in (body, body.get('data') if isinstance(body.get('data'), dict) else {}):
        record = holder.get('iib_status') or holder.get('iibStatus') or (holder if ('status' in holder) else None)
        if isinstance(record, dict) and (record.get('policy_number') or record.get('policyNumber')) == policy_number:
            status = record.get('status')
            if isinstance(status, str):
                return status
    return None


def preflight(tasks, transport):
    """Read-only: the current status of each task's policy. Sends no recovery request."""
    out = []
    for t in tasks:
        try:
            code, body = transport.status(t['policy_number'], str(uuid.uuid4()))
            out.append(dict(task=t['id'], policy_ref=t['policy_ref'], http=code, status=status_of(body, t['policy_number'])))
        except Refused as exc:
            out.append(dict(task=t['id'], policy_ref=t['policy_ref'], http=None, status=None, note=str(exc)))
    return out


# ------------------------------------------------------------------ Doer
def run_doer(tasks, approval, transport, run_dir, *, polls=4, interval=2.0, sleep=time.sleep, progress=None, global_ledger=None):
    if len(tasks) > MAX_POLICIES:
        raise Refused(f'refusing {len(tasks)} policies: the hard cap is {MAX_POLICIES}')
    if not approval or approval.get('digest') != plan_digest(tasks):
        raise Refused('no valid approval for this exact batch')
    ledger = Path(run_dir) / 'ledger.jsonl'
    used = {json.loads(line)['key'] for line in ledger.read_text().splitlines()} if ledger.exists() else set()
    if global_ledger and Path(global_ledger).exists():
        used |= {json.loads(line)['key'] for line in Path(global_ledger).read_text().splitlines() if line.strip()}
    results = []
    for task in tasks:
        pn, key = task['policy_number'], f"{task['policy_ref']}:{PLAYBOOK}:1"
        out = dict(task=task['id'], policy_ref=task['policy_ref'], steps=[], outcome=None)
        results.append(out)
        if progress:
            progress(results, False)
        if key in used:
            out.update(outcome='skipped_idempotent', note='This recovery was already attempted.')
            continue
        try:
            _, body = transport.status(pn, str(uuid.uuid4()))
            before = status_of(body, pn)
            out['steps'].append(f'status before: {before}' + (f' ({transport.status_source})' if getattr(transport, 'status_source', None) else ''))
            if before != 'FAILURE':
                out.update(outcome='abstained', note=f'Status is {before}, not FAILURE; nothing was sent.')
                continue
            entry = json.dumps(dict(key=key, t=_now(), policy_ref=task['policy_ref'], action=PLAYBOOK, run_id=Path(run_dir).name)) + '\n'
            for path in (ledger, global_ledger):      # record the attempt BEFORE sending so a crash can never double-send
                if path:
                    with Path(path).open('a') as f:
                        f.write(entry)
            code, rbody = transport.recover(pn)
            out['steps'].append(f'POST recovery: HTTP {code} ' + str(rbody or '').replace(pn, task['policy_ref'])[:160])
            if not 200 <= code < 300:
                out.update(outcome='recovery_rejected', note=f'The service answered HTTP {code}.')
                continue
            after = None
            for _ in range(polls):
                sleep(interval)
                _, body = transport.status(pn, str(uuid.uuid4()))
                after = status_of(body, pn)
                out['steps'].append(f'status after: {after}' + (f' ({transport.status_source})' if getattr(transport, 'status_source', None) else ''))
                if after in CONFIRMED:
                    break
            out['outcome'] = 'verified' if after in CONFIRMED else ('still_failing' if after == 'FAILURE' else 'awaiting_proof')
        except Refused as exc:
            out.update(outcome='blocked', note=str(exc))
        if progress:
            progress(results, False)
    return results


# ------------------------------------------------------------------ tracker
def tracker(run_id, tasks, rejected, overflow, approval, results, simulated, running=False):
    by_task = {r['task']: r for r in results}
    rows = []
    for t in tasks:
        r = by_task.get(t['id'])
        rows.append(dict(task=t['id'], policy_ref=t['policy_ref'], endpoint=t['endpoint'], failed_at=t['failed_at'],
                         stages=dict(analyst=True, supervisor=True, approved=bool(approval), doer=bool(r and r['outcome'] not in (None, 'blocked')),
                                     verified=bool(r and r['outcome'] == 'verified')),
                         outcome=(r['outcome'] or 'in_progress') if r else 'pending', steps=r['steps'] if r else [], note=(r or {}).get('note')))
    verified = sum(1 for r in rows if r['stages']['verified'])
    return dict(run_id=run_id, simulated=simulated, generated_at=_now(), cap=MAX_POLICIES, assigned=len(tasks),
                overflow_untouched=overflow, rejected_by_analyst=len(rejected), approval=approval and
                {k: approval[k] for k in ('digest', 'approved_by', 'approved_at')},
                verified=verified, running=running, complete=(not running) and bool(tasks) and verified == len(tasks), rows=rows)


def render_html(t):
    stages = ('analyst', 'supervisor', 'approved', 'doer', 'verified')
    labels = ('Analyst flagged', 'Supervisor assigned', 'Approved', 'Doer recovered', 'Verified')
    head = ''.join(f'<th>{l}</th>' for l in labels)
    body = ''
    for r in t['rows']:
        cells = ''.join(f'<td class="{"ok" if r["stages"][s] else "no"}">{"✓" if r["stages"][s] else "·"}</td>' for s in stages)
        body += f'<tr><td class="mono">{escape(r["task"])}</td><td class="mono">{escape(r["policy_ref"])}</td>{cells}<td>{escape(r["outcome"])}</td></tr>'
    banner = (f'✓ {t["verified"]} of {t["assigned"]} policies recovered and verified' if t['complete']
              else f'{t["verified"]} of {t["assigned"]} verified: needs attention')
    sim = '<div class="sim">SIMULATION · synthetic policies and local stand-in services · nothing production was called</div>' if t['simulated'] else ''
    return f'''<!doctype html><meta charset="utf-8"><title>Vahan recovery tracker</title>
<style>body{{font:15px system-ui;margin:32px;color:#21183b}}.sim{{background:#fff4d6;border:1px solid #e7c765;padding:8px 12px;border-radius:8px;margin-bottom:16px}}
.banner{{font-size:22px;font-weight:600;padding:16px;border-radius:12px;background:{'#e6f6ea' if t['complete'] else '#fdecec'};margin-bottom:20px}}
table{{border-collapse:collapse;width:100%}}th,td{{padding:8px 10px;border-bottom:1px solid #eee;text-align:center}}th:first-child,td:first-child{{text-align:left}}
.ok{{color:#1a7f37;font-weight:700}}.no{{color:#bbb}}.mono{{font-family:ui-monospace,monospace}}.meta{{color:#685a81;margin-top:16px;font-size:13px}}</style>
{sim}<div class="banner">{banner}</div>
<table><tr><th>Task</th><th>Policy ref</th>{head}<th>Outcome</th></tr>{body}</table>
<div class="meta">Run {escape(t['run_id'])} · cap {t['cap']} · {t['overflow_untouched']} eligible policy(ies) left untouched · {t['rejected_by_analyst']} rejected by the Analyst ·
approved by {escape((t['approval'] or {}).get('approved_by', '—'))} · policy numbers are masked; a recovery request is a receipt, only a later status of SUCCESS or UPLOADED counts as verified.</div>'''


# ------------------------------------------------------------------ orchestration
def save_run(run_id, tasks, extra):
    run_dir = RUNS / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    private = run_dir / 'tasks.private.json'          # holds the real policy numbers; owner-only, gitignored (.owe/)
    private.write_text(json.dumps(tasks))
    os.chmod(private, 0o600)
    (run_dir / 'plan.json').write_text(json.dumps(dict(
        extra, digest=plan_digest(tasks), tasks=[{k: v for k, v in t.items() if k != 'policy_number'} for t in tasks])))
    return run_dir


def write_tracker(run_dir, data):
    (run_dir / 'tracker.json').write_text(json.dumps(data, indent=2))
    (run_dir / 'tracker.html').write_text(render_html(data))


def plan(rows, run_id=None, source='bigquery'):
    run_id = run_id or datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    eligible, rejected = analyst(rows, exclude=set() if source == 'simulation' else attempted_refs())
    tasks, overflow = supervise(eligible)
    reasons = {}
    for r in rejected:
        key = re.sub(r'\d+ days', 'N days', r['reason'])
        reasons[key] = reasons.get(key, 0) + 1
    endpoints = {}
    for c in eligible:
        endpoints[c['endpoint']] = endpoints.get(c['endpoint'], 0) + 1
    stats = dict(rows_read=len(rows), eligible=len(eligible), rejected=len(rejected), rejected_reasons=reasons,
                 eligible_by_endpoint=endpoints, window_days=MAX_FAILURE_AGE_DAYS,
                 oldest_eligible=eligible[0]['failed_at'] if eligible else None,
                 newest_eligible=eligible[-1]['failed_at'] if eligible else None)
    run_dir = save_run(run_id, tasks, dict(run_id=run_id, source=source, rejected=rejected, overflow=overflow,
                                            stats=stats, created_at=_now()))
    write_tracker(run_dir, tracker(run_id, tasks, rejected, overflow, None, [], source == 'simulation'))
    return run_id, run_dir, tasks, rejected, overflow


def execute(run_id, digest, transport, *, approver, simulated=False, **doer_kw):
    run_dir = RUNS / run_id
    tasks = json.loads((run_dir / 'tasks.private.json').read_text())
    plan_meta = json.loads((run_dir / 'plan.json').read_text())
    if digest != plan_digest(tasks):
        raise Refused('the approval digest does not match this batch')
    approval = approve(tasks, approver)
    live = lambda results, done: write_tracker(run_dir, tracker(run_id, tasks, plan_meta['rejected'], plan_meta['overflow'],
                                                                approval, results, simulated, running=not done))
    live([], False)
    results = run_doer(tasks, approval, transport, run_dir, progress=live,
                       global_ledger=None if simulated else attempts_file(), **doer_kw)
    data = tracker(run_id, tasks, plan_meta['rejected'], plan_meta['overflow'], approval, results, simulated)
    write_tracker(run_dir, data)
    return data, run_dir


def candidates_sql(table=None):
    """The read-only replay restricted to failures from the last MAX_FAILURE_AGE_DAYS days."""
    from domains.auto.vahan_attempts import UPLOAD_STATUS_TABLE
    from domains.auto.vahan_mapping import render_warehouse_sql
    replay = Path(__file__).with_name('vahan_upload_failure_replay.sql').read_text()
    tail = 'WHERE latest_includes_failure;'
    assert replay.rstrip().endswith(tail)
    windowed = replay.rstrip()[:-len(tail)] + (f'WHERE latest_includes_failure AND latest_status_at_utc >= '
                                               f'TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {MAX_FAILURE_AGE_DAYS} DAY);')
    return render_warehouse_sql(windowed, table or os.environ.get('OWE_VAHAN_UPLOAD_TABLE') or UPLOAD_STATUS_TABLE)


def _bigquery_rows():
    from owe.discovery.connectors.bigquery import Warehouse
    from owe.discovery.guards import Denied
    try:
        return Warehouse()._run('vahan_recovery_candidates', candidates_sql(), scans_data=True).rows
    except Denied as exc:
        raise Refused(f'BigQuery is unavailable: {exc}') from None


def view(run_id):
    """What the app may show: the plan and tracker without policy numbers."""
    run_dir = RUNS / run_id
    plan_meta = json.loads((run_dir / 'plan.json').read_text())
    return dict(plan=plan_meta, tracker=json.loads((run_dir / 'tracker.json').read_text()))


def list_runs(limit=8):
    out = []
    for d in sorted(RUNS.glob('*'), key=lambda p: p.stat().st_mtime, reverse=True)[:limit] if RUNS.exists() else []:
        try:
            t = json.loads((d / 'tracker.json').read_text())
            out.append(dict(run_id=d.name, simulated=t['simulated'], assigned=t['assigned'], verified=t['verified'],
                            complete=t['complete'], running=t.get('running', False), generated_at=t['generated_at']))
        except (OSError, ValueError, KeyError):
            continue
    return out


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    sub.add_parser('simulate', help='full end-to-end run on synthetic policies and local stand-in services')
    pl = sub.add_parser('plan', help='Analyst + Supervisor from the BigQuery replay; sends nothing')
    pl.add_argument('--rows', type=Path, help='use a replay JSON file instead of BigQuery')
    ex = sub.add_parser('execute', help='Doer: needs your approval digest and OWE_VAHAN_RECOVERY_LIVE=1')
    ex.add_argument('--run', required=True)
    ex.add_argument('--approve', required=True, metavar='DIGEST')
    ex.add_argument('--by', required=True, help='who approves')
    a = p.parse_args(argv)
    try:
        if a.cmd == 'simulate':
            from domains.auto.vahan_sim import simulate
            data, run_dir = simulate()
        elif a.cmd == 'plan':
            rows = json.loads(a.rows.read_text()) if a.rows else _bigquery_rows()
            run_id, run_dir, tasks, rejected, overflow = plan(rows)
            print(f'Run {run_id}: {len(tasks)} task(s) assigned (cap {MAX_POLICIES}), {overflow} left untouched, {len(rejected)} rejected.')
            for t in tasks:
                print(f"  {t['id']}  {t['policy_ref']}  {t['endpoint']}  failed {t['failed_at']}")
            print(f'Nothing was sent. To approve exactly this batch:\n  python3 -m domains.auto.vahan_recovery execute --run {run_id} --approve {plan_digest(tasks)} --by <your name>')
            return 0
        else:
            data, run_dir = execute(a.run, a.approve, live_transport(), approver=a.by)
        print(f"{'COMPLETE' if data['complete'] else 'INCOMPLETE'}: {data['verified']}/{data['assigned']} verified. Tracker: {run_dir / 'tracker.html'}")
        return 0 if data['complete'] else 1
    except Refused as exc:
        raise SystemExit(f'Refused: {exc}') from None


if __name__ == '__main__':
    raise SystemExit(main())
