import base64
import http.client
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

from apps.workspace.server import ThreadingHTTPServer, make_handler
from config.settings import Settings, load_settings
from core.identity import Principal, employee_from_claims
from domains.support.fixtures import records
from memory.investigations import InvestigationStore
from integrations.google_data_access import GOOGLE_DATA_SCOPES
from integrations.google_identity import GoogleGrant


class FakeIdentity:
    def login_url(self, state, nonce, verifier, *, data_scopes=()):
        return 'https://example.test/oauth?' + urlencode({'state': state, 'scope': ' '.join(data_scopes)})

    def exchange_login(self, code, nonce, verifier):
        principal = Principal(f'google:{code}', f'{code}@example.test', f'{code} Employee', code)
        granted = {
            'declined': (),
            'with-data': ('bigquery', 'drive'),
        }.get(code, ('bigquery',))
        grant = GoogleGrant(f'employee-bigquery-token-{code}', frozenset(GOOGLE_DATA_SCOPES[name] for name in granted))
        return principal, grant

    def data_url(self, state, nonce, verifier, employee, data_scopes):
        return 'https://example.test/oauth?' + urlencode({
            'state': state, 'login_hint': employee.id, 'scope': ' '.join(data_scopes),
        })


class FakeGateway:
    def __init__(self):
        self.last_model = None
        self.invalid = False

    def models(self, key):
        if key.endswith('rejected'):
            raise ValueError('Bifrost did not accept this virtual key.')
        return ['openai/demo-model', 'openai/second-model']

    def complete(self, key, model, instructions, prompt):
        self.last_model = model
        if self.invalid:
            return '{}'
        data = json.loads(prompt)
        assignments = dict(zip(data['examples'], data['allowed_paths'], strict=True))
        assignments['0'] = 'not-arrived/no-message'
        return json.dumps(assignments)


class PlatformTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec('cryptography'), 'requires platform extras')
    def test_google_to_github_redirect_and_automatic_pinned_trace(self):
        self.verify_linked_github_trace(use_mcp=False)

    @unittest.skipUnless(importlib.util.find_spec('cryptography'), 'requires platform extras')
    def test_start_trace_uses_mcp_and_pins_only_approved_sources(self):
        self.verify_linked_github_trace(use_mcp=True)

    def verify_linked_github_trace(self, use_mcp):
        from cryptography.fernet import Fernet

        self.start(Settings(auth_mode='google', origin='https://owe.example.test', github_client_id='test-client',
                            github_client_secret='test-secret', github_installation_id='42',
                            encryption_key=Fernet.generate_key().decode(),
                            github_mcp_binary=Path(sys.executable).resolve() if use_mcp else None),
                   model_gateways={'bifrost': FakeGateway()})
        _, login, _ = self.call('/auth/login?next=pulse')
        state = parse_qs(urlsplit(login['Location']).query)['state'][0]
        _, google, _ = self.call('/auth/callback?' + urlencode({'state': state, 'code': 'first'}),
                                 cookie=login['Set-Cookie'].split(';')[0])
        self.assertEqual('/auth/github?next=pulse', google['Location'])
        session = next(value.split(';')[0] for value in google.get_all('Set-Cookie') if value.startswith('owe_session='))
        _, authorization, _ = self.call(google['Location'], cookie=session)
        params = parse_qs(urlsplit(authorization['Location']).query)
        self.assertEqual(['S256'], params['code_challenge_method'])
        grant = {'access_token': 'synthetic-github-access', 'refresh_token': 'synthetic-github-refresh', 'expires_in': 3600}
        callback = '/auth/github/callback?' + urlencode({'state': params['state'][0], 'code': 'github-code'})
        self.assertEqual('/auth/login?next=settings/connections', self.call(callback)[1]['Location'])
        with patch('integrations.github_identity.GitHubIdentity.exchange', return_value=('first-github', grant)):
            self.assertEqual('/?github=connected#pulse', self.call(callback, cookie=session)[1]['Location'])
            self.assertEqual('/?github=failed#settings/connections', self.call(callback, cookie=session)[1]['Location'])
        self.assertNotIn(grant['access_token'].encode(), self.path.read_bytes())

        sha = 'a' * 40
        fetched = []

        def code_search(query, token):
            self.assertEqual(grant['access_token'], token)
            self.assertTrue(query.startswith('org:ackotech '))
            return {'items': [{'repository': {'full_name': 'ackotech/delivery'}, 'path': 'send.ts'},
                              {'repository': {'full_name': 'ackotech/unapproved'}, 'path': 'other.ts'}]}

        def github_response(path, token):
            fetched.append(path)
            self.assertEqual(grant['access_token'], token)
            if path.startswith('/search/code?'):
                self.assertFalse(use_mcp, 'MCP mode must not silently fall back to REST search')
                return code_search(parse_qs(urlsplit(path).query)['q'][0], token)
            if path == '/repos/ackotech/delivery/commits?per_page=1':
                return [{'sha': sha}]
            self.assertEqual('/repos/ackotech/delivery/contents/send.ts?ref=' + sha, path)
            source = b'export function postPolicyDocumentDelivery() { return null; }'
            return {'type': 'file', 'encoding': 'base64', 'size': len(source), 'content': base64.b64encode(source).decode()}

        allowed = {'total_count': 1, 'repositories': [{'owner': {'login': 'ackotech'}, 'full_name': 'ackotech/delivery'}]}
        with patch('integrations.github_identity.github_request', return_value=allowed), \
                patch('integrations.github_trace.github_request', side_effect=github_response), \
                patch('integrations.github_mcp.GitHubMCP.search_code', side_effect=code_search) as mcp:
            status, _, run = self.call('/api/discovery', {'intent': 'Trace policy document delivery'}, cookie=session)
            self.assertEqual(202, status)
            completed = self.wait_trace(run, cookie=session)
            result = completed['result']
            self.assertEqual(use_mcp, mcp.called)
        self.assertEqual('code_only', result['status'], completed['activity'])
        self.assertTrue(fetched)
        self.assertTrue(all('unapproved' not in path for path in fetched))
        self.assertEqual(sha, result['github_sources'][0]['commit'])
        self.assertIn('/blob/' + sha + '/send.ts#L1', result['github_sources'][0]['url'])
        self.assertNotIn('return null', json.dumps(result))
        self.assertEqual('Candidate located', result['diagnosis']['status'])
        self.assertEqual(result['github_sources'][0]['url'], result['diagnosis']['evidence'][0]['url'])
        status, _, review = self.call(f"/api/investigations/{run['id']}?format=journey-review", cookie=session)
        self.assertEqual(200, status)
        self.assertEqual(result['product_journey'], review)
        self.assertFalse(review['activate'])
        self.assertEqual(200, self.call('/api/agent-access', {'key': 'sk-bf-synthetic-first'}, cookie=session)[0])
        with patch('core.model_access.ModelAccess.complete', side_effect=AssertionError('Model must not be called')):
            status, _, turns = self.call('/api/trace/conversation', {
                'id': run['id'], 'question': 'Where is the issue?', 'provider': 'bifrost',
                'model': 'openai/second-model',
            }, cookie=session)
        self.assertEqual(200, status)
        self.assertEqual('Saved Trace review', turns[-1]['configuration']['model'])
        self.assertEqual(result['github_sources'][0]['url'], turns[-1]['reply']['evidence'][0]['url'])

        if use_mcp:
            self.assertIn('via GitHub MCP', json.dumps(completed['activity']))

    @unittest.skipUnless(importlib.util.find_spec('cryptography'), 'requires platform extras')
    def test_trace_conversation_restores_memory_and_keeps_it_private(self):
        from cryptography.fernet import Fernet

        prompts = []

        class ConversationGateway(FakeGateway):
            def complete(self, key, model, instructions, prompt):
                self.last_model = model
                data = json.loads(prompt)
                prompts.append(data)
                evidence_ids = ['not-in-evidence'] if data['question'] == 'Is there more?' else [card['id'] for card in data['evidence']][:1]
                return json.dumps({'answer': 'The pinned source shows a path.', 'next_step': 'Check observations.',
                                   'evidence_ids': evidence_ids, 'basis': 'The source supports a possible path.'})

        gateway = ConversationGateway()
        self.start(Settings(auth_mode='google', origin='https://owe.example.test',
                            encryption_key=Fernet.generate_key().decode()), model_gateways={'bifrost': gateway})
        owner, other = self.sign_in('first'), self.sign_in('second')
        self.call('/api/agent-access', {'key': 'sk-bf-synthetic-first'}, cookie=owner)
        _, _, run = self.call('/api/investigations', {'issue_id': 'policy-document'}, cookie=owner)
        result = self.wait_trace(run, cookie=owner)['result']
        self.assertEqual('needs_sources', result['status'])
        self.assertFalse(result['stages'])
        route = '/api/trace/conversation'
        payload = {'id': run['id'], 'question': 'What does the evidence show?', 'provider': 'bifrost',
                   'model': 'openai/second-model', 'skills': ['owe-root-cause-analysis']}
        self.assertEqual(404, self.call(route, payload, cookie=other)[0])
        self.assertEqual(400, self.call(route, {**payload, 'model': 'unavailable'}, cookie=owner)[0])
        attachment = 'export function sendPolicy() { return null; }'
        status, _, turns = self.call(route, {**payload, 'code': attachment, 'code_filename': 'delivery.ts'}, cookie=owner)
        self.assertEqual(200, status)
        self.assertEqual('openai/second-model', gateway.last_model)
        self.assertEqual(['owe-root-cause-analysis'], turns[0]['configuration']['skills'])
        self.assertEqual('owe-root-cause-analysis', prompts[0]['skills'][0]['name'])
        self.assertTrue(turns[0]['reply']['evidence'])
        self.assertTrue(turns[0]['reply']['basis'])
        self.assertIn('Read your code attachment', [event['title'] for event in turns[0]['activity']])
        self.assertEqual({'C1': attachment}, prompts[0]['code_excerpts'])
        self.assertFalse(prompts[0]['synthetic'])
        self.assertNotIn(attachment, json.dumps(turns))
        self.assertEqual(200, self.call(route, {**payload, 'question': 'What should we check next?'}, cookie=owner)[0])
        self.assertEqual(payload['question'], prompts[1]['prior_turns'][0]['question'])
        self.assertEqual(502, self.call(route, {**payload, 'question': 'Is there more?'}, cookie=owner)[0])
        history_path = f"{route}/{run['id']}"
        self.assertEqual(404, self.call(history_path, cookie=other)[0])
        reread = self.call(history_path, cookie=owner)[2]
        self.assertEqual(['complete', 'complete', 'failed'], [turn['state'] for turn in reread])
        self.assertIsNone(reread[-1]['reply'])
        self.assertEqual('stopped', reread[-1]['activity'][-1]['status'])

        _, _, similar = self.call('/api/investigations', {'issue_id': 'policy-document'}, cookie=owner)
        self.wait_trace(similar, cookie=owner)
        status, _, reused = self.call(route, {**payload, 'id': similar['id']}, cookie=owner)
        self.assertEqual(200, status)
        self.assertEqual([{'id': run['id'], 'title': 'Policy documents missing', 'reason': 'Same Pulse issue', 'reused': True}],
                         reused[0]['reply']['related_traces'])
        self.assertEqual('history', reused[0]['reply']['evidence'][0]['kind'])
        self.assertEqual('H1', prompts[-1]['historical_context'][0]['id'])
        self.assertEqual({}, prompts[-1]['code_excerpts'])

        self.call('/api/agent-access', {'key': 'sk-bf-synthetic-second'}, cookie=other)
        _, _, isolated = self.call('/api/investigations', {'issue_id': 'policy-document'}, cookie=other)
        self.wait_trace(isolated, cookie=other)
        status, _, result = self.call(route, {**payload, 'id': isolated['id']}, cookie=other)
        self.assertEqual(200, status)
        self.assertEqual([], result[0]['reply']['related_traces'])

    def start(self, settings=None, model_gateways=None, bigquery=None):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'test.sqlite'
        self.origin = (settings or Settings()).origin
        self.gateway = FakeGateway()
        handler = make_handler(InvestigationStore(self.path), settings, FakeIdentity() if settings else None, self.gateway, model_gateways, bigquery)
        self.addCleanup(handler.close_trace_worker)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        self.addCleanup(self.server.server_close)
        worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)

    def call(self, path, body=None, cookie=None, origin=None, accept=None):
        headers = {'Accept': accept} if accept else {}
        if cookie:
            headers['Cookie'] = cookie
        if body is not None:
            headers.update({'Content-Type': 'application/json', 'Origin': origin or self.origin})
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        try:
            connection.request('POST' if body is not None else 'GET', path,
                               body=json.dumps(body) if body is not None else None, headers=headers)
            response = connection.getresponse()
            payload = response.read()
            if response.getheader('Content-Type', '').startswith('application/x-ndjson'):
                return response.status, response.headers, [json.loads(line) for line in payload.splitlines()]
            return response.status, response.headers, json.loads(payload) if payload else None
        finally:
            connection.close()

    def sign_in(self, code):
        status, headers, _ = self.call('/auth/login')
        self.assertEqual(303, status)
        state = parse_qs(urlsplit(headers['Location']).query)['state'][0]
        login = headers['Set-Cookie'].split(';')[0]
        route = '/auth/callback?' + urlencode({'state': state, 'code': code})
        self.assertEqual('/?signin=failed', self.call(route)[1]['Location'])
        status, headers, _ = self.call(route, cookie=login)
        self.assertEqual((303, '/'), (status, headers['Location']))
        self.assertEqual('/?signin=failed', self.call(route, cookie=login)[1]['Location'])
        session = next(value for value in headers.get_all('Set-Cookie') if value.startswith('owe_session='))
        self.assertIn('HttpOnly', session)
        self.assertIn('Secure', session)
        return session.split(';')[0]

    def wait_update(self, queued, cookie=None):
        for _ in range(200):
            job = self.call(f"/api/pulse/updates/{queued['id']}", cookie=cookie)[2]
            if job['status'] in {'succeeded', 'failed'}:
                return job
            time.sleep(0.01)
        self.fail('Background update did not settle.')

    def wait_trace(self, queued, cookie=None):
        for _ in range(400):
            status, _, run = self.call(f"/api/investigations/{queued['id']}", cookie=cookie)
            self.assertEqual(200, status)
            if run['status'] in {'succeeded', 'failed'}:
                return run
            time.sleep(0.01)
        self.fail('Background discovery did not settle.')

    def test_snapshot_changes_on_refresh_and_survives_failed_refresh(self):
        self.start()
        route = '/api/pulse?lob=Motor'
        status, _, first = self.call(route)
        self.assertEqual(200, status)
        with patch('apps.workspace.server.records', side_effect=ValueError('source down')):
            self.assertEqual(first, self.call(route)[2])
            code, _, queued = self.call('/api/pulse/refresh', {'lob': 'Motor'})
            self.assertEqual(202, code)
            self.assertEqual('failed', self.wait_update(queued)['status'])
        self.assertEqual(first, self.call(route)[2])
        self.assertFalse(self.call('/api/pulse?lob=Life')[2]['source_connected'])
        self.assertEqual(400, self.call('/api/pulse/refresh', {'lob': 'Life'})[0])
        release = threading.Event()

        def paused_records():
            if not release.wait(2):
                raise ValueError('Test worker did not release.')
            return records()

        with patch('apps.workspace.server.records', side_effect=paused_records):
            queued = self.call('/api/pulse/refresh', {'lob': 'Motor'})[2]
            try:
                self.assertEqual(first, self.call(route)[2])
                self.assertEqual(409, self.call('/api/pulse/refresh', {'lob': 'Motor'})[0])
            finally:
                release.set()
            refreshed = self.wait_update(queued)['snapshot']
        self.assertNotEqual(first['refreshed_at'], refreshed['refreshed_at'])
        self.assertEqual(refreshed, self.call(route)[2])

    def test_hierarchy_tracing_and_ownership_use_the_same_saved_snapshot(self):
        self.start()
        self.call('/api/agent-access', {'demo': True})
        route = '/api/pulse?lob=Motor'
        snapshot = self.call(route)[2]
        issue = next(item for item in snapshot['issues'] if item['id'] == 'policy-document')
        self.assertEqual((84, 13, 3), (issue['tickets'], issue['escalations'], issue['linked_tickets']))

        def reconcile(node):
            if node['children']:
                for field in ('tickets', 'escalations', 'pending', 'linked_tickets'):
                    self.assertEqual(node[field], sum(child[field] for child in node['children']))
                for child in node['children']:
                    reconcile(child)

        reconcile(issue)
        base = {'portfolio': 'Motor', 'snapshot': snapshot['refreshed_at'], 'issue_id': issue['id']}
        scopes = [{'path': path, **base} for path in ([], ['not-arrived'], ['not-arrived', 'waiting-after-payment'])]
        for scope, level in zip(scopes, (1, 2, 3)):
            payload = {**scope, 'outcome': f'Customer can open their L{level} policy document.', 'proof': 'Access check.'}
            status, _, draft = self.call('/api/pulse/ownership', payload)
            self.assertEqual((200, level, 'draft'), (status, draft['level'], draft['status']))
        self.assertEqual(3, len(self.call('/api/pulse/ownership')[2]))
        trace = self.wait_trace(self.call('/api/investigations', scopes[-1])[2])
        self.assertEqual(['demo-order-b'], trace['scope']['sample_case_ids'])
        self.assertEqual(1, trace['result']['sample_cases'])
        self.assertEqual(0, trace['result']['stages'][2]['observed_cases'])
        self.assertEqual(24, trace['scope']['ticket_count'])
        self.assertEqual(snapshot['refreshed_at'], trace['scope']['snapshot_at'])
        self.assertEqual('document.accessible', trace['result']['outcome_id'])
        self.assertEqual([1, 0, 0, 0], [edge['co_observed_cases'] for edge in trace['result']['transitions']])
        no_match = self.wait_trace(self.call('/api/investigations', {**base, 'path': ['link-error']})[2])
        self.assertEqual('code_only', no_match['result']['status'])
        self.assertEqual(snapshot, self.call(route)[2])
        self.wait_update(self.call('/api/pulse/refresh', {'lob': 'Motor'})[2])
        self.assertEqual(409, self.call('/api/investigations', scopes[-1])[0])

    def test_every_demo_problem_launches_the_background_agent(self):
        self.start()
        self.call('/api/agent-access', {'demo': True})
        snapshot = self.call('/api/pulse?lob=All')[2]
        jobs = []

        def launch(issue_id, node):
            status, _, queued = self.call('/api/investigations', {
                'issue_id': issue_id, 'path': node['path'], 'portfolio': 'All', 'snapshot': snapshot['refreshed_at'],
            })
            self.assertEqual((202, 'queued'), (status, queued['status']))
            jobs.append((issue_id, node, queued))
            for child in node['children']:
                launch(issue_id, child)

        for issue in snapshot['issues']:
            launch(issue['id'], issue)
        root_workflows = set()
        for issue_id, node, queued in jobs:
            with self.subTest(issue=issue_id, path=node['path']):
                run = self.wait_trace(queued)
                self.assertEqual('succeeded', run['status'])
                result = run['result']
                self.assertGreaterEqual(len(result['stages']), 2)
                self.assertTrue(result['repo_is_synthetic'])
                self.assertTrue(all(':' in stage['source_ref'] for stage in result['stages']))
                if issue_id != 'policy-document':
                    self.assertTrue(result['standalone_examples'])
                    self.assertTrue(result['support_signals'])
                if not node['path']:
                    root_workflows.add(result['workflow_id'])
        self.assertEqual(9, len(root_workflows))
        self.assertEqual(snapshot, self.call('/api/pulse?lob=All')[2])

    def test_changed_problem_and_guidance_start_fresh_discovery(self):
        self.start()
        self.call('/api/agent-access', {'demo': True})
        url = '/api/discovery'
        status, _, first = self.call(url, {'intent': 'Why is my motor policy document missing after payment?'})
        self.assertEqual(202, status)
        done = self.wait_trace(first)
        plan = done['result']['skill_plan']
        self.assertEqual('1.1.0', plan['catalog_version'])
        self.assertEqual('trace.map_journey', plan['steps'][0]['handler'])
        events = self.call(f"/api/investigations/{first['id']}", accept='application/x-ndjson')[2]
        self.assertTrue(any(event['type'] == 'activity' and 'Pinned Git' in event['data']['label'] for event in events))
        self.assertEqual(done, events[-1]['data'])
        status, _, edited = self.call(url, {'from_run': first['id'], 'intent': 'My refund has not reached my account',
                                           'repository_hint': 'Support journeys demo', 'api_hint': '/gateway/refunds/settlement',
                                           'event_hint': 'refund.failed'})
        self.assertEqual(202, status)
        self.assertNotEqual(first['id'], edited['id'])
        self.assertEqual(first['id'], edited['parent_id'])
        completed = self.wait_trace(edited)
        self.assertEqual('motor_refund_status', completed['result']['workflow_id'])
        self.assertIn('refund.failed', completed['result']['outcome_ids'])
        activity = [step['label'] for step in completed['activity']]
        self.assertIn('API hint matched the code path.', activity)
        self.assertIn('Event hint matched the code path.', activity)
        self.assertTrue(any('Matched the repository hint' in step for step in activity))
        status, _, hinted = self.call(url, {'intent': 'Trace where this outcome gets blocked',
                                           'api_hint': '/health/claims/cashless'})
        self.assertEqual(202, status)
        self.assertEqual('health_cashless_status', self.wait_trace(hinted)['result']['workflow_id'])
        status, _, event_only = self.call(url, {'intent': 'Trace where this outcome gets blocked',
                                              'event_hint': 'refund.failed'})
        self.assertEqual(202, status)
        self.assertEqual('motor_refund_status', self.wait_trace(event_only)['result']['workflow_id'])
        self.assertIn(edited['id'], {run['id'] for run in self.call('/api/investigations')[2]})
        self.assertEqual('purchase_motor_policy', self.wait_trace(first)['result']['workflow_id'])
        self.assertEqual([first['id']], [run['id'] for run in self.call(f"/api/investigations?before={edited['id']}")[2]])
        status, _, draft = self.call('/api/discovery/ownership', {
            'id': edited['id'], 'outcome': 'Customer receives the refund.', 'proof': 'Settlement reference.',
        })
        self.assertEqual((200, 'draft'), (status, draft['status']))
        self.assertEqual(completed['result']['git_revision'], draft['git_revision'])
        self.assertEqual(draft, self.call(f"/api/investigations/{edited['id']}")[2]['ownership'])
        self.assertNotIn('ownership', self.call(f"/api/investigations/{first['id']}")[2])

    def test_skill_catalog_and_blocked_specialist(self):
        self.start()
        status, _, catalog = self.call('/api/skills')
        self.assertEqual(200, status)
        self.assertEqual(70, len(catalog['skills']))
        self.assertEqual({'trace.map_journey', 'trace.inspect_pinned_sources', 'pulse.classify'},
                         {entry['runtime_handler'] for entry in catalog['skills']} - {None})
        status, _, reference = self.call('/api/skills/owe-bigquery-lineage')
        self.assertEqual((200, True), (status, reference['reference_only']))
        self.assertIn('WarehouseLineageGraph', reference['markdown'])
        self.assertEqual(404, self.call('/api/skills/missing')[0])
        status, _, run = self.call('/api/discovery', {'intent': 'Investigate BigQuery lineage for customer activity.'})
        self.assertEqual(202, status)
        result = self.wait_trace(run)['result']
        self.assertEqual('needs_sources', result['status'])
        steps = result['skill_plan']['steps']
        self.assertEqual('owe-bigquery-lineage', steps[-1]['skill'])
        self.assertTrue(all(step['status'] == 'blocked' and step['handler'] is None for step in steps))

    def test_discovery_continues_after_start_response(self):
        self.start()
        self.call('/api/agent-access', {'demo': True})
        from agents.journey_mapping.mapper import map_journey

        reading = threading.Event()
        release = threading.Event()

        def delayed(scope, reader, progress):
            progress({'label': 'Waiting for a source response', 'status': 'running'})
            reading.set()
            if not release.wait(3):
                raise ValueError('Test did not release the source.')
            return map_journey(scope, reader, progress)

        with patch('apps.workspace.server.map_journey', side_effect=delayed):
            status, _, run = self.call('/api/investigations', {'issue_id': 'refund-pending'})
            try:
                self.assertEqual(202, status)
                self.assertTrue(reading.wait(1))
                active = self.call(f"/api/investigations/{run['id']}")[2]
                self.assertEqual('running', active['status'])
                self.assertIn('Waiting for a source response', [step['label'] for step in active['activity']])
            finally:
                release.set()
            self.assertEqual('succeeded', self.wait_trace(run)['status'])

    def test_interrupted_discovery_resumes_with_history_intact(self):
        from core.discovery_intake import scope_intent
        from core.investigation import InvestigationService

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'test.sqlite'
            store = InvestigationStore(path)
            scope = scope_intent('Trace this synthetic workflow', 'demo', 'demo')
            queued = store.queue(scope, 'employee')
            self.assertEqual(scope.intent, store.claim(queued['id']).intent)
            store.append(queued['id'], {'label': 'Opened a source', 'status': 'complete'})
            restarted_store = InvestigationStore(path)
            worker = InvestigationService(restarted_store, lambda scope, progress: {'status': 'needs_sources'})
            worker.resume()
            worker.close()
            run = restarted_store.get(queued['id'])
            self.assertEqual('succeeded', run['status'])
            self.assertEqual('Opened a source', run['activity'][0]['label'])
            self.assertIn('Restarting', run['activity'][1]['label'])

    def test_workspace_selection_rejects_an_unverified_domain(self):
        claims = {'nonce': 'n', 'sub': '123', 'hd': 'example.test', 'email': 'employee@example.test', 'email_verified': True}
        self.assertEqual('google:123', employee_from_claims(claims, ('example.test', 'second.test'), 'n').id)
        with self.assertRaises(ValueError):
            employee_from_claims({**claims, 'hd': 'other.test'}, ('example.test', 'second.test'), 'n')
        with self.assertRaises(ValueError):
            employee_from_claims(claims, ('example.test',), 'wrong')

    def test_workspace_domain_allowlist_covers_multiple_verified_hosted_domains(self):
        domains = ('example.test', 'second.test')
        claims = {'nonce': 'once', 'email_verified': True, 'email': 'alias@example.test'}
        for domain, sub in zip(domains, ('one', 'two'), strict=True):
            employee = employee_from_claims({**claims, 'hd': domain, 'sub': sub}, domains, 'once')
            self.assertEqual('google:' + sub, employee.id)
        with self.assertRaises(ValueError):
            employee_from_claims({**claims, 'sub': 'consumer'}, domains, 'once')
        with self.assertRaises(ValueError):
            employee_from_claims({**claims, 'sub': 'unverified', 'hd': domains[0], 'email_verified': False}, domains, 'once')

    @unittest.skipUnless(importlib.util.find_spec('cryptography'), 'requires platform extras')
    def test_employee_only_needs_key_for_classification_and_credential_is_private(self):
        from cryptography.fernet import Fernet

        self.start(Settings(auth_mode='google', origin='https://owe.example.test',
                            bifrost_enabled=True, encryption_key=Fernet.generate_key().decode()))
        self.assertEqual(401, self.call('/api/pulse')[0])
        a = self.sign_in('employee-a')
        b = self.sign_in('employee-b')
        self.assertIsNone(self.call('/api/session')[2]['email'])
        self.assertEqual(('employee-a Employee', 'employee-a@example.test'), tuple(self.call('/api/session', cookie=a)[2][key]
                                                                        for key in ('name', 'email')))
        self.assertEqual(200, self.call('/api/pulse', cookie=a)[0])
        status, _, error = self.call('/api/pulse/refresh', {'lob': 'Motor'}, cookie=a)
        self.assertEqual((403, 'model_key_required'), (status, error['code']))
        self.assertEqual(403, self.call('/api/agent-access', {'key': 'sk-bf-synthetic-example'}, cookie=a,
                                        origin='https://wrong.example.test')[0])
        key = 'sk-bf-synthetic-example'
        access = self.call('/api/agent-access', {'key': key}, cookie=a)[2]
        self.assertTrue(access['connected'])
        self.assertEqual('openai/demo-model', access['selected_model'])
        self.assertFalse(self.call('/api/agent-access', cookie=b)[2]['connected'])
        self.call('/api/agent-access', {'key': 'sk-bf-synthetic-employee-b'}, cookie=b)
        snapshot = self.call('/api/pulse', cookie=a)[2]
        draft = {'portfolio': 'Motor', 'snapshot': snapshot['refreshed_at'], 'issue_id': 'policy-document',
                 'path': ['not-arrived'], 'outcome': 'Customer receives the link.', 'proof': 'Delivery receipt.'}
        self.assertEqual(200, self.call('/api/pulse/ownership', draft, cookie=a)[0])
        self.assertEqual([], self.call('/api/pulse/ownership', cookie=b)[2])
        run = self.call('/api/investigations', {'issue_id': 'policy-document'}, cookie=a)[2]
        self.assertEqual(404, self.call(f"/api/investigations/{run['id']}", cookie=b)[0])
        self.assertEqual([], self.call('/api/investigations', cookie=b)[2])
        self.assertEqual(404, self.call(f"/api/investigations?before={run['id']}", cookie=b)[0])
        self.assertEqual(404, self.call('/api/discovery', {'from_run': run['id'], 'intent': 'Understand motor policy checkout.'}, cookie=b)[0])
        self.assertEqual(404, self.call('/api/discovery/ownership', {'id': run['id']}, cookie=b)[0])
        self.assertNotIn(key.encode(), self.path.read_bytes())
        self.assertEqual(400, self.call('/api/agent-access', {'key': 'sk-bf-synthetic-rejected'}, cookie=a)[0])
        self.assertEqual(access, self.call('/api/agent-access', cookie=a)[2])
        self.call('/api/agent-access/model', {'model': 'openai/second-model'}, cookie=a)
        queued = self.call('/api/pulse/refresh', {'lob': 'Motor'}, cookie=a)[2]
        self.assertEqual(404, self.call(f"/api/pulse/updates/{queued['id']}", cookie=b)[0])
        published = self.wait_update(queued, cookie=a)['snapshot']
        self.assertEqual('openai/second-model', self.gateway.last_model)
        self.assertEqual('bifrost', published['classification'])
        self.assertEqual('owe-issue-taxonomy', published['skill_plan']['steps'][0]['skill'])
        issue = next(issue for issue in published['issues'] if issue['id'] == 'policy-document')
        self.assertEqual(84, issue['tickets'])
        delivery = next(node for node in issue['children'] if node['path'] == ['not-arrived'])
        self.assertEqual([38], [node['tickets'] for node in delivery['children']])
        self.gateway.invalid = True
        queued = self.call('/api/pulse/refresh', {'lob': 'Motor'}, cookie=a)[2]
        self.assertEqual('failed', self.wait_update(queued, cookie=a)['status'])
        self.assertEqual(published, self.call('/api/pulse', cookie=a)[2])
        self.assertFalse(self.call('/api/agent-access/remove', {}, cookie=a)[2]['connected'])
        self.assertEqual(200, self.call('/api/pulse', cookie=a)[0])
        status, _, error = self.call('/api/pulse/refresh', {'lob': 'Motor'}, cookie=a)
        self.assertEqual((403, 'model_key_required'), (status, error['code']))

    @unittest.skipUnless(importlib.util.find_spec('cryptography'), 'requires platform extras')
    def test_provider_selection_is_private_and_does_not_fall_back(self):
        from cryptography.fernet import Fernet

        bifrost, direct = FakeGateway(), FakeGateway()
        self.start(Settings(auth_mode='google', origin='https://owe.example.test', bifrost_enabled=True,
                            model_providers=('bifrost', 'openai', 'anthropic', 'gemini'), encryption_key=Fernet.generate_key().decode()),
                   model_gateways={'bifrost': bifrost, 'openai': direct, 'anthropic': FakeGateway(), 'gemini': FakeGateway()})
        employee = self.sign_in('first')
        second = self.sign_in('second')
        self.assertEqual(401, self.call('/api/settings')[0])
        _, _, settings = self.call('/api/settings', cookie=employee)
        self.assertEqual('proposed', settings['role_model_status'])
        self.assertEqual({'bigquery', 'drive', 'sheets', 'github', 'jira', 'gmail', 'slack', 'google-chat'},
                         {item['id'] for item in settings['connections']})
        self.assertTrue(all(item['status'] == 'Admin setup required' for item in settings['connections']))
        route = '/api/agent-access'
        self.assertEqual(400, self.call(route, {'provider': 'compatible', 'key': 'test-disabled-key'}, cookie=employee)[0])
        self.assertEqual(200, self.call(route, {'key': 'sk-bf-synthetic-first'}, cookie=employee)[0])
        for provider in ('anthropic', 'gemini'):
            self.assertEqual(200, self.call(route, {'provider': provider, 'key': f'test-{provider}-key'}, cookie=employee)[0])
        status, _, profile = self.call(route, {'provider': 'openai', 'key': 'test-direct-provider-key'}, cookie=employee)
        self.assertEqual(200, status)
        self.assertTrue(all(provider['connected'] for provider in profile['providers'].values()))
        self.assertEqual('bifrost', profile['provider'])
        self.assertFalse(self.call(route, cookie=second)[2]['providers']['openai']['connected'])
        self.assertNotIn(b'test-direct-provider-key', self.path.read_bytes())
        self.assertNotIn('test-direct-provider-key', json.dumps(profile))

        choice = {'provider': 'openai', 'model': 'openai/second-model'}
        self.assertEqual(400, self.call(route + '/model', choice, cookie=second)[0])
        self.assertEqual(400, self.call(route + '/model', {**choice, 'model': 'unlisted-model'}, cookie=employee)[0])
        self.assertEqual('bifrost', self.call(route, cookie=employee)[2]['provider'])
        model = self.call(route + '/model', choice, cookie=employee)[2]
        self.assertEqual('openai', model['provider'])
        queued = self.call('/api/pulse/refresh', {'lob': 'Motor'}, cookie=employee)[2]
        self.assertEqual('openai', self.wait_update(queued, cookie=employee)['snapshot']['classification'])
        self.assertEqual('openai/second-model', direct.last_model)
        self.assertIsNone(bifrost.last_model)
        status, _, removed = self.call(route + '/remove', {'provider': 'openai'}, cookie=employee)
        self.assertEqual(200, status)
        self.assertTrue(removed['providers']['bifrost']['connected'])
        self.assertFalse(removed['connected'])
        self.assertEqual(200, self.call('/api/pulse', cookie=employee)[0])
        status, _, error = self.call('/api/pulse/refresh', {'lob': 'Motor'}, cookie=employee)
        self.assertEqual((403, 'model_key_required'), (status, error['code']))

    def test_workspace_oauth_restores_safe_destinations_and_runs_without_key(self):
        settings = Settings(auth_mode='google', origin='https://owe.example.test', workspace_domain='example.test',
                            client_id='test-client', client_secret='test-secret')
        settings.validate()
        self.start(settings)
        status, headers, _ = self.call('/auth/login?next=trace/1234567890abcdef12345678')
        self.assertEqual(303, status)
        state = parse_qs(urlsplit(headers['Location']).query)['state'][0]
        flow = headers['Set-Cookie'].split(';')[0]
        route = '/auth/callback?' + urlencode({'state': state, 'code': 'parth'})
        status, headers, _ = self.call(route, cookie=flow)
        self.assertEqual((303, '/#trace/1234567890abcdef12345678'), (status, headers['Location']))
        session = next(value.split(';')[0] for value in headers.get_all('Set-Cookie') if value.startswith('owe_session='))
        self.assertEqual('parth', self.call('/api/session', cookie=session)[2]['given_name'])
        self.assertEqual('/#pulse', self.call('/auth/login?next=pulse', cookie=session)[1]['Location'])
        self.assertEqual('/', self.call('/auth/login?next=https%3A%2F%2Fexample.invalid', cookie=session)[1]['Location'])
        self.assertEqual(200, self.call('/api/pulse', cookie=session)[0])
        self.assertEqual(202, self.call('/api/investigations', {'issue_id': 'refund-pending'}, cookie=session)[0])
        status, _, job = self.call('/api/pulse/refresh', {'lob': 'Health'}, cookie=session)
        self.assertEqual(202, status)
        self.assertEqual('succeeded', self.wait_update(job, cookie=session)['status'])
        self.assertEqual('/?signin=signed-out', self.call('/auth/logout', {}, cookie=session)[1]['Location'])
        self.assertEqual(401, self.call('/api/pulse', cookie=session)[0])

    def test_bigquery_check_uses_the_same_employee_and_does_not_delay_entry(self):
        release = threading.Event()

        class FakeBigQuery:
            binding = 'synthetic-project|synthetic-data.demo.approved|US'

            def __init__(self):
                self.calls = []

            def check(self, token):
                self.calls.append(token)
                if token.endswith('-first'):
                    release.wait(timeout=2)
                    return 'verified'
                return 'denied'

        bigquery = FakeBigQuery()
        self.start(Settings(auth_mode='google', origin='https://owe.example.test'), bigquery=bigquery)
        first = self.sign_in('first')

        def status(cookie):
            return next(item for item in self.call('/api/settings', cookie=cookie)[2]['connections'] if item['id'] == 'bigquery')

        def wait_check(cookie):
            for _ in range(100):
                result = status(cookie)
                if result['status'] != 'Checking access':
                    return result
                time.sleep(0.01)
            self.fail('BigQuery check did not finish.')

        try:
            self.assertTrue(status(first)['can_check'])
            self.assertEqual('Checking access', status(first)['status'])
            self.assertEqual(200, self.call('/api/pulse', cookie=first)[0])
        finally:
            release.set()
        self.assertEqual('Access verified', wait_check(first)['status'])

        second = self.sign_in('second')
        self.assertEqual('Access denied', wait_check(second)['status'])
        declined = self.sign_in('declined')
        self.assertEqual('Authorization incomplete', status(declined)['status'])
        self.assertEqual(200, self.call('/api/pulse', cookie=declined)[0])

        status_code, headers, _ = self.call('/auth/google-data', cookie=second)
        self.assertEqual(303, status_code)
        state = parse_qs(urlsplit(headers['Location']).query)['state'][0]
        flow = headers['Set-Cookie'].split(';')[0]
        route = '/auth/callback?' + urlencode({'state': state, 'code': 'first'})
        self.call(route, cookie=second + '; ' + flow)
        self.assertEqual('Authorization incomplete', status(second)['status'])
        self.assertEqual(['employee-bigquery-token-first', 'employee-bigquery-token-second'], bigquery.calls)
        self.assertNotIn(b'employee-bigquery-token', self.path.read_bytes())

    def test_google_data_scopes_are_requested_together_and_checked_independently(self):
        class VerifiedBigQuery:
            binding = 'demo-project|demo-data.demo.approved|US'

            def check(self, token):
                return 'verified'

        settings = Settings(auth_mode='google', origin='https://owe.example.test',
                            drive_file_id='approved-drive-file', sheets_file_id='approved-sheet')
        with patch('integrations.google_data_access.GoogleFileAccess.check', autospec=True, return_value='verified') as file_check:
            self.start(settings, bigquery=VerifiedBigQuery())
            status, headers, _ = self.call('/auth/login')
            self.assertEqual(303, status)
            auth = parse_qs(urlsplit(headers['Location']).query)
            self.assertEqual(set(GOOGLE_DATA_SCOPES.values()), set(auth['scope'][0].split()))
            self.assertNotIn('scope', parse_qs(urlsplit(self.call('/auth/login?basic=1')[1]['Location']).query))
            flow = headers['Set-Cookie'].split(';')[0]
            route = '/auth/callback?' + urlencode({'state': auth['state'][0], 'code': 'with-data'})
            status, headers, _ = self.call(route, cookie=flow)
            self.assertEqual((303, '/'), (status, headers['Location']))
            session = next(value.split(';')[0] for value in headers.get_all('Set-Cookie') if value.startswith('owe_session='))
            for _ in range(100):
                items = self.call('/api/settings', cookie=session)[2]['connections']
                checks = {item['id']:item['status'] for item in items if item['can_check']}
                if 'Checking access' not in checks.values():
                    break
                time.sleep(0.01)
            self.assertEqual({'drive': 'Access verified', 'sheets': 'Authorization incomplete', 'bigquery': 'Access verified'}, checks)
            self.assertEqual(['drive'], [call.args[0].source for call in file_check.call_args_list])
            self.assertEqual(200, self.call('/api/pulse', cookie=session)[0])
            self.assertNotIn(b'employee-bigquery-token', self.path.read_bytes())

    def test_drive_and_sheets_checks_read_identifiers_only(self):
        from integrations.google_data_access import GoogleFileAccess

        cases = (
            ('drive', 'https://www.googleapis.com/drive/v3/files/file123', 'id,trashed', {'id': 'file123'}),
            ('sheets', 'https://sheets.googleapis.com/v4/spreadsheets/file123', 'spreadsheetId', {'spreadsheetId': 'file123'}),
        )
        for source, url, fields, payload in cases:
            with self.subTest(source=source), patch('requests.get') as get:
                response = get.return_value.__enter__.return_value
                response.status_code = 200
                response.json.return_value = payload
                self.assertEqual('verified', GoogleFileAccess(source, 'file123').check('test-token'))
                self.assertEqual((url,), get.call_args.args)
                self.assertEqual(fields, get.call_args.kwargs['params']['fields'])
                self.assertFalse(get.call_args.kwargs['allow_redirects'])
                response.status_code = 403
                self.assertEqual('denied', GoogleFileAccess(source, 'file123').check('test-token'))

    def test_managed_bigquery_does_not_need_employee_oauth_and_checks_workspace_once(self):
        class ManagedProbe:
            binding = 'managed-probe-test'

            def __init__(self):
                self.tokens = []

            def check(self, token):
                self.tokens.append(token)
                return 'verified'

        probe = ManagedProbe()
        self.start(Settings(auth_mode='google', origin='https://owe.example.test',
                            bigquery_service_account='probe@example-test.iam.gserviceaccount.com'), bigquery=probe)
        _, headers, _ = self.call('/auth/login')
        self.assertNotIn('scope', parse_qs(urlsplit(headers['Location']).query))
        first, second = self.sign_in('first'), self.sign_in('second')
        for session in (first, second):
            for _ in range(100):
                cards = self.call('/api/settings', cookie=session)[2]['connections']
                card = next(item for item in cards if item['id'] == 'bigquery')
                if card['status'] != 'Checking access':
                    break
                time.sleep(0.01)
            self.assertEqual(('Workspace service account', 'Access verified', False),
                             (card['identity'], card['status'], card['requires_consent']))
        self.assertEqual([''], probe.tokens)
        self.assertEqual(404, self.call('/auth/google-data', cookie=first)[0])

    def test_configured_service_account_never_falls_back_to_the_employee_token(self):
        from integrations.bigquery_access import BigQueryAccess
        from google.auth.exceptions import RefreshError

        checker = BigQueryAccess('synthetic-project', 'synthetic-data.demo.approved', '',
                                 'probe@example-test.iam.gserviceaccount.com')
        with patch.object(checker, 'managed_token', side_effect=RefreshError('Denied')), \
                patch('integrations.bigquery_access.build_opener') as opener:
            with self.assertRaises(RefreshError):
                checker.check('employee-token')
            opener.assert_not_called()

    def test_bigquery_query_is_only_a_dry_run_on_the_configured_view(self):
        from io import BytesIO
        from integrations.bigquery_access import BigQueryAccess

        checker = BigQueryAccess('synthetic-project', 'synthetic-data.demo.approved', 'US')
        with patch('integrations.bigquery_access.build_opener') as opener:
            opener.return_value.open.return_value = BytesIO(b'{"totalBytesProcessed":"0"}')
            self.assertEqual('verified', checker.check('synthetic-token'))
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual('https://bigquery.googleapis.com/bigquery/v2/projects/synthetic-project/queries', request.full_url)
        self.assertEqual('Bearer synthetic-token', request.get_header('Authorization'))
        self.assertEqual({
            'query': 'SELECT 1 FROM `synthetic-data.demo.approved` LIMIT 0',
            'useLegacySql': False, 'dryRun': True, 'location': 'US',
        }, json.loads(request.data))

    def test_local_bigquery_key_requires_private_file_and_matching_account(self):
        from integrations.bigquery_access import BIGQUERY_SCOPE, BigQueryAccess

        principal = 'probe@example-test.iam.gserviceaccount.com'
        with tempfile.TemporaryDirectory() as directory, \
                patch('google.oauth2.service_account.Credentials.from_service_account_info') as load_key:
            key_file = Path(directory) / 'bigquery.json'
            checker = BigQueryAccess('synthetic-project', 'synthetic-data.demo.approved', 'US', principal, key_file)
            key = {'type': 'service_account', 'client_email': principal,
                   'token_uri': 'https://oauth2.googleapis.com/token'}
            key_file.write_text(json.dumps(key))
            key_file.chmod(0o644)
            with self.assertRaisesRegex(ValueError, 'private Google key file'):
                checker.local_key_credential()
            key_file.chmod(0o600)
            for invalid in ({'client_email': 'other@example-test.iam.gserviceaccount.com'},
                            {'token_uri': 'https://external.invalid/token'}):
                key_file.write_text(json.dumps({**key, **invalid}))
                with self.assertRaisesRegex(ValueError, 'private Google key file'):
                    checker.local_key_credential()
            load_key.assert_not_called()
            key_file.write_text(json.dumps(key))
            self.assertIs(checker.local_key_credential(), load_key.return_value)
            load_key.assert_called_once_with(key, scopes=[BIGQUERY_SCOPE])

    def test_loads_only_the_registered_google_web_client_file(self):
        callback = 'http://127.0.0.1:8775/auth/callback'
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, clear=True):
            root = Path(directory)
            credentials = root / 'web-client.json'
            config = root / 'owe.env'
            config.write_text(
                f'OWE_AUTH_MODE=google\nOWE_WORKSPACE_DOMAIN=example.test\nOWE_GOOGLE_CLIENT_FILE={credentials}\n'
            )
            client = {'client_id': 'example-client', 'client_secret': 'private-value', 'redirect_uris': [callback]}
            credentials.write_text(json.dumps({'web': client}))
            settings = load_settings(config)
            self.assertEqual(('google', 'example-client'), (settings.auth_mode, settings.client_id))
            self.assertNotIn('private-value', repr(settings))
            credentials.write_text(json.dumps({'installed': client}))
            with self.assertRaisesRegex(ValueError, 'Web application JSON'):
                load_settings(config)
            client['redirect_uris'] = ['http://localhost:8775/auth/callback']
            credentials.write_text(json.dumps({'web': client}))
            with self.assertRaisesRegex(ValueError, 'authorized redirect URI'):
                load_settings(config)

    def test_helix_style_google_callback_uses_the_same_validated_session_flow(self):
        settings = Settings(auth_mode='google', origin='https://owe.example.test',
                            google_callback_path='/api/auth/callback', workspace_domain='example.test',
                            client_id='test-client', client_secret='test-secret')
        settings.validate()
        self.assertEqual('https://owe.example.test/api/auth/callback', settings.google_callback)
        self.start(settings)
        _, headers, _ = self.call('/auth/login?next=settings/profile')
        state = parse_qs(urlsplit(headers['Location']).query)['state'][0]
        flow = headers['Set-Cookie'].split(';')[0]
        query = urlencode({'state': state, 'code': 'employee'})
        self.assertEqual(401, self.call('/auth/callback?' + query, cookie=flow)[0])
        status, headers, _ = self.call('/api/auth/callback?' + query, cookie=flow)
        self.assertEqual((303, '/#settings/profile'), (status, headers['Location']))
        session = next(value.split(';')[0] for value in headers.get_all('Set-Cookie') if value.startswith('owe_session='))
        self.assertEqual('employee@example.test', self.call('/api/session', cookie=session)[2]['email'])

    def test_demo_mode_cannot_be_used_outside_local(self):
        with self.assertRaises(ValueError):
            Settings(environment='staging', origin='https://owe.example.test').validate()
