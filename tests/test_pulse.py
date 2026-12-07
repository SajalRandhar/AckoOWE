import json
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

from apps.workspace.server import make_handler
from core.pulse import Escalation, Ticket, summarize
from memory.investigations import InvestigationStore


class CountingTests(unittest.TestCase):
    def test_distinct_desk_keys_and_reported_only(self):
        issues = [{'id': 'docs', 'lob': 'Motor'}]
        tickets = [Ticket('gi', '1', 'docs', '2026-11-23'), Ticket('life', '1', 'docs', '2026-11-23'),
                   Ticket('gi', '2', 'docs', '2026-11-23', child=True)]
        escalations = [Escalation(('gi', '1'), True, 'Open'), Escalation(('gi', '1'), True, 'Open'),
                       Escalation(('life', '1'), False, 'Open'), Escalation(('gi', '2'), True, 'Open')]
        result = summarize(issues, tickets, escalations, 'Motor')
        self.assertEqual((2, 1, 1), (result['tickets'], result['escalations'], result['pending']))
        self.assertEqual(100, result['issues'][0]['cumulative'])


class LocalFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'test.sqlite'
        handler = make_handler(InvestigationStore(self.path))
        self.addCleanup(handler.close_trace_worker)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        self.addCleanup(self.server.server_close)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join)
        self.addCleanup(self.server.shutdown)
        self.base = f'http://127.0.0.1:{self.server.server_port}'
        self.api('/api/agent-access', {'demo': True})

    def api(self, route, body=None):
        data = json.dumps(body).encode() if body is not None else None
        with urlopen(Request(self.base + route, data=data, headers={'Content-Type': 'application/json'}), timeout=5) as response:
            return json.load(response)

    def settle(self, queued):
        for _ in range(200):
            run = self.api(f"/api/investigations/{queued['id']}")
            if run['status'] == 'succeeded':
                return run
            time.sleep(0.01)
        self.fail('Trace did not complete.')

    def test_problem_handoff_pins_scope_and_saves_missing_proof(self):
        pulse = self.api('/api/pulse?lob=Motor')
        self.assertEqual(245, pulse['tickets'])
        self.assertEqual(32, pulse['escalations'])
        self.assertEqual(100, pulse['issues'][-1]['cumulative'])
        body = {'issue_id': pulse['issues'][0]['id']}
        run = self.settle(self.api('/api/investigations', body))
        self.assertEqual(pulse['source_version'], run['scope']['source_version'])
        self.assertEqual([4, 3, 2, 1, 1], [stage['observed_cases'] for stage in run['result']['stages']])
        self.assertEqual(2, run['result']['stages'][3]['missing_cases'])
        self.assertRegex(run['result']['git_revision'], r'^[0-9a-f]{40}$')
        self.assertEqual(run, self.api(f"/api/investigations/{run['id']}"))
        self.assertEqual(run, InvestigationStore(self.path).get(run['id']))

    def test_unsupported_problem_keeps_evidence_gap(self):
        run = self.settle(self.api('/api/discovery', {'intent': 'I need to understand my dental reimbursement.'}))
        self.assertEqual('needs_sources', run['result']['status'])
        self.assertEqual([], run['result']['stages'])
