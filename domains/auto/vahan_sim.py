"""SYNTHETIC stand-ins for the two Vahan services, for the end-to-end demo only. Nothing here touches production.

The status service reports FAILURE until a recovery request arrives, then STARTED on the next read and SUCCESS after.
Policy numbers are made up (SIM2026...). Used by `python3 -m domains.auto.vahan_recovery simulate`.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


class Sim:
    def __init__(self, policies):
        self.status = {p: 'FAILURE' for p in policies}
        self.reads_after_recovery = {}
        self.recovery_calls = []
        self.lock = threading.Lock()

    def server(self):
        sim = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                url = urlparse(self.path)
                pn = (parse_qs(url.query).get('policyNumber') or [''])[0]
                with sim.lock:
                    if pn not in sim.status:
                        return self._send(404, {'error': 'unknown policy'})
                    if pn in sim.reads_after_recovery:
                        n = sim.reads_after_recovery[pn] = sim.reads_after_recovery[pn] + 1
                        sim.status[pn] = 'STARTED' if n == 1 else 'SUCCESS'
                    return self._send(200, {'iib_status': {'policy_number': pn, 'status': sim.status[pn]}})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
                pn = body.get('policy_number')
                with sim.lock:
                    if pn not in sim.status:
                        return self._send(404, {'error': 'unknown policy'})
                    sim.recovery_calls.append(pn)
                    sim.reads_after_recovery[pn] = 0
                return self._send(200, {'accepted': True})

        return ThreadingHTTPServer(('127.0.0.1', 0), Handler)


def replay_rows(policies):
    """Replay-shaped rows: the supplied policies plus decoys the Analyst must reject."""
    from datetime import datetime, timedelta, timezone
    at = lambda hours: (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    rows = [dict(policy_number=p, policy_suffix=0, upload_endpoint='OLD_VEHICLE_URL', latest_status='FAILURE',
                 latest_status_at_utc=at(24 - i), newer_policy_version_seen=False,
                 uploaded_on_an_endpoint=False) for i, p in enumerate(policies)]
    base = dict(policy_suffix=0, upload_endpoint='NEW_VEHICLE_URL', latest_status_at_utc=at(2),
                newer_policy_version_seen=False, uploaded_on_an_endpoint=False)
    rows += [dict(base, policy_number='SIM2026DECOY4/00', latest_status='FAILURE', latest_status_at_utc=at(24 * 400)),
             dict(base, policy_number='SIM2026DECOY1/00', latest_status='AMBIGUOUS'),
             dict(base, policy_number='SIM2026DECOY2/00', latest_status='FAILURE', newer_policy_version_seen=True),
             dict(base, policy_number='SIM2026DECOY3/00', latest_status='FAILURE', uploaded_on_an_endpoint=True)]
    return rows


def start_services(policies):
    """Local stand-ins on a free port. Returns (transport, stop)."""
    from domains.auto import vahan_recovery as vr
    sim = Sim(policies)
    httpd = sim.server()
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    host = f'127.0.0.1:{httpd.server_address[1]}'

    def stop():
        httpd.shutdown()
        httpd.server_close()
    transport = vr.HttpTransport(f'http://{host}', f'http://{host}', {host})
    transport.sim = sim
    return transport, stop


def simulate(n_failing=8):
    from datetime import datetime, timezone
    from domains.auto import vahan_recovery as vr
    policies = [f'SIM2026{i:04d}/00' for i in range(1, n_failing + 1)]     # more than the cap, on purpose
    transport, stop = start_services(policies)
    try:
        run_id, run_dir, tasks, _, _ = vr.plan(replay_rows(policies), source='simulation',
                                               run_id='SIM-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
        data, run_dir = vr.execute(run_id, vr.plan_digest(tasks), transport, approver='demo operator (simulation)',
                                   simulated=True, interval=0.05)
    finally:
        stop()
    data['recovery_calls_received'] = len(transport.sim.recovery_calls)
    vr.write_tracker(run_dir, data)
    return data, run_dir
