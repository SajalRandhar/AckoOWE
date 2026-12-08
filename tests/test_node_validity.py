"""Node validity policy v1 and the case-journey binding to the vahan fixture source.

The owner-confirmed rule: a journey node is operational only with a bound proof
signal and a composed verification curl — "practical, not just human-sensible".
The mapper records unverified steps as source gaps outside the graph.
"""
import shlex
import shutil
import tempfile
import unittest
from pathlib import Path

import demo_env  # hermetic env; must precede any owe import

from owe.engine import Engine
from owe.skills.journey_mapping import curls, validity
from owe.skills.journey_mapping.agent import draft_journey
from owe.skills.journey_mapping.properties import backfill_node
from owe.skills.publisher.agent import validate as validate_journey

VAHAN_STATES = ['customer.action_initiated', 'policy.details_ready', 'vahan.upload_prepared',
               'vahan.upload_submitted', 'vahan.response_received', 'vahan.policy_update_confirmed',
               'customer.status_visible', 'support.contact_created', 'recovery.confirmed']

VAHAN_HANDOFF = {
    'case': 'c-test-vahan',
    'problem': {
        'title': 'RTO: Vahan Upload — policy updated',
        'lob': 'auto',
        'journey': 'RTO: Vahan Upload (auto): ' + ' → '.join(VAHAN_STATES),
        'statement': 'Auto customers contact support about Vahan policy updates.',
    },
    'states': {sid: {'status': 'gap', 'sources': [],
                     'gap': {'state': sid, 'missing': f'No verified production source for {sid}.'}}
               for sid in VAHAN_STATES},
}


class NodeValidity(unittest.TestCase):
    """Validity policy v1: proof + verification curl per node, and the approval gate that enforces it."""

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        cls.e = Engine(cls.dir / 'state', fresh=True)
        cls.draft = cls.e.discover(VAHAN_HANDOFF['problem']['statement'], handoff=VAHAN_HANDOFF)
        cls.ids = {s['id']: s for s in cls.draft['states']}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def read_case(self, *args):
        return self.e._tool_case_read('acko-rto-vahan', *args)

    def test_1_case_source_repos_build_with_a_probe_and_an_idempotent_redrive(self):
        repo = self.e.dir / 'repos' / 'acko-rto-vahan'
        self.assertTrue((repo / '.git').exists(), 'the case-scoped fixture source is a real git repository')
        sha = self.read_case('rev-parse', 'HEAD').strip()
        routes = curls.scan_routes(self.read_case, sha)
        gets = [r for r in routes if r['method'] == 'GET']
        self.assertTrue(gets and all(r['passive'] for r in gets), 'every GET in the fixture is a passive probe')
        self.assertEqual(gets[0]['path'], '/vahan/cases/{order_id}/status')
        redrive = next(r for r in routes if 'redrive' in r['path'])
        self.assertEqual(redrive['method'], 'POST', 'the re-drive is a write, never offered as a GET')
        self.assertIsNotNone(redrive['idempotent_line'], 'the re-drive carries an idempotency guard')
        token = next(r for r in routes if r['path'] == '/vahan/auth/token')
        self.assertEqual(token['method'], 'POST')
        self.assertNotIn('vahan.', token['doc'], 'the token route names no re-drivable topic: it can never be mistaken for a recovery action')

    def test_2_every_case_step_binds_to_pinned_code_and_becomes_operational(self):
        self.assertEqual(set(self.ids), set(VAHAN_STATES))
        binding = self.draft['case_binding']
        self.assertEqual(binding['service'], 'acko-rto-vahan')
        self.assertEqual(binding['unbound'], [], 'all nine case states are emitted by the case source')
        for st in self.ids.values():
            v = st['validity']
            self.assertTrue(v['valid'], st['id'])
            self.assertTrue(st['emitters'], f'{st["id"]} carries a code-verified emitter')
            self.assertNotEqual(st['source']['name'], 'Unbound')
            vc = st['verification_curl']
            self.assertEqual(vc['tier'], 'candidate', f'{st["id"]}: fixture hosts never claim code-verified')
            self.assertEqual(vc['path'], '/vahan/cases/{order_id}/status')
            self.assertIn('rto-vahan.internal.acko.tech', vc['value'])
            self.assertIn('/vahan/auth/token', vc['note'],
                          'the verification curl names the API that issues its bearer token')
            self.assertIn(f'verify a customer via GET /vahan/cases/{{order_id}}/status', v['definition'])
            self.assertEqual(v['policy_version'], validity.NODE_VALIDITY_POLICY['version'])
        # the fixture is honestly labeled: fixture-prefixed tables, never a live warehouse claim
        self.assertTrue(self.ids['customer.action_initiated']['source']['table'].startswith('fixture.'))

    def test_3_the_code_graph_replaces_the_tickets_linear_guess(self):
        edges = {e['id'] for e in self.draft['edges']}
        self.assertIn('vahan.response_received→vahan.policy_update_confirmed', edges)
        self.assertIn('vahan.response_received→support.contact_created', edges,
                      'the support fallback branches off the RTO response, as the code runs it')
        self.assertNotIn('customer.status_visible→support.contact_created', edges,
                         'the ticket enumerated support after visibility; the code disagrees and the code wins')
        mid = self.ids['vahan.upload_submitted']
        self.assertGreater(mid['stats']['n'], 10, 'the deployed fixture code fed the sample')
        self.assertGreater(mid['sla_percentiles']['p50'], 0)
        self.assertEqual(mid['sla_basis'], 'observed p50 in the synthetic sample')

    def test_4_recovery_is_a_documented_re_drive_or_an_explicit_gap(self):
        mid = self.ids['vahan.upload_submitted']
        rc = mid['recovery_curl']
        self.assertEqual(rc['method'], 'POST')
        self.assertTrue(shlex.split(rc['value'])[-1].endswith('/redrive'))
        self.assertIn('"step":', rc['value'], 'the fixture expects step in the request body')
        fields = {p['name']: p for p in rc['parameters']}
        self.assertEqual(fields['step']['value'], rc['topic'])
        self.assertEqual(fields['order_id']['location'], 'path')
        self.assertFalse(rc['runtime_verified'])
        self.assertEqual(rc['tier'], 'candidate')
        self.assertIn('/vahan/auth/token', rc['note'],
                      'the recovery curl names the API that issues its bearer token')
        term = self.ids['customer.status_visible']
        self.assertEqual((term['recovery_curl'] or {}).get('tier'), 'gap',
                         'a terminal has no recovery action: documented, never guessed')
        self.assertTrue(term['validity']['valid'], 'validity needs the verification curl, not a recovery action')

    def test_5_case_hints_anchor_research_but_only_operational_states_enter_the_graph(self):
        hints = ['customer.action_started', 'policy.change_effective', 'vahan.upload_eligible',
                 'vahan.upload_submitted', 'vahan.upload_acknowledged', 'vahan.policy_update_confirmed',
                 'customer.status_informed', 'support.contact_created', 'recovery.confirmed']
        handoff = {**VAHAN_HANDOFF, 'states': {
            sid: {'status': 'gap', 'sources': [], 'gap': {'missing': 'Source evidence pending.'}}
            for sid in hints}}
        draft = self.e.discover('Vahan case with process labels', handoff=handoff)
        self.assertEqual({s['id'] for s in draft['states']}, set(VAHAN_STATES))
        self.assertTrue(all(s['validity']['valid'] for s in draft['states']))
        self.assertEqual(len(draft['source_gaps']), 5)
        self.assertTrue(all(e['evidence'] for e in draft['edges']))
        self.assertFalse(draft['publishable'])

    def test_6_unbound_cases_need_sources(self):
        lost = {'case': 'c-lost', 'problem': {'journey': 'Unknown journey (auto): a → b'},
                'states': {'nothing.known': {'status': 'gap', 'sources': []},
                           'also.unknown': {'status': 'gap', 'sources': []}}}
        draft = self.e.discover('Unknown journey', handoff=lost)
        self.assertEqual(draft['states'], [])
        self.assertEqual(draft['edges'], [])
        self.assertTrue(any('nothing.known' in gap for gap in draft['source_gaps']))
        self.assertTrue(self.e.save_journey()['ok'])
        self.assertFalse(self.e.approve()['ok'])
        self.assertFalse(draft['publishable'])
        self.assertNotIn('case_binding', draft)

    def test_casebook_configuration_can_be_approved_before_runtime_activation(self):
        with tempfile.TemporaryDirectory() as path:
            engine = Engine(Path(path), fresh=True)
            draft = engine.discover('Vahan configuration review', handoff=VAHAN_HANDOFF)
            self.assertFalse(draft['publishable'])
            for node in draft['states']:
                result = engine.approve_node(node['id'], checks=dict(evidence=True, timing=True, recovery=True))
                self.assertTrue(result['ok'], result)
            saved = engine.save_journey()
            self.assertTrue(saved['ok'], saved)
            result = engine.approve()
            self.assertTrue(result['ok'], result)
            self.assertEqual(engine.journeybook[0]['status'], 'approved')
            result = engine.publish()
            self.assertFalse(result['ok'], result)
            self.assertIn('runtime sources', ' '.join(result['errors']))
            self.assertIsNone(engine.active_version())
            self.assertEqual(engine.journeybook[0]['status'], 'approved')

    def test_6b_passive_probe_must_cover_the_state_and_edges_cannot_skip_it(self):
        sha = self.read_case('rev-parse', 'HEAD').strip()

        def read_with_missing_status_binding(*args):
            result = self.read_case(*args)
            if args == ('show', f'{sha}:service/status_api.py'):
                return '\n'.join(line for line in result.splitlines() if "'vahan.upload_prepared':" not in line)
            return result

        draft = draft_journey(read_with_missing_status_binding, sha, [], 0, 'Vahan',
                              hosts=self.e.hosts.view(), service='acko-rto-vahan')
        self.assertEqual({s['id'] for s in draft['states']}, set(VAHAN_STATES) - {'vahan.upload_prepared'})
        self.assertTrue(any('vahan.upload_prepared' in gap for gap in draft['source_gaps']))
        self.assertFalse(any('vahan.upload_prepared' in e['id'] for e in draft['edges']))
        self.assertNotIn('policy.details_ready→vahan.upload_submitted', {e['id'] for e in draft['edges']})
        self.assertFalse(draft['publishable'])

    def test_7_migration_backfills_validity_and_resets_approvals(self):
        old = dict(id='legacy.step', label='Legacy', kind='step', emitters=[], sla_min=30,
                   source=dict(name='Unbound', table='unbound'), approval=dict(id='rec-old', digest='x'))
        backfill_node(old, 'legacy-journey')
        self.assertFalse(old['validity']['valid'])
        self.assertTrue(old['validity']['definition'].startswith('Gap —'))
        self.assertIsNone(old['verification_curl'])
        self.assertEqual(old['evidence_tiers']['migration'],
                         'backfilled defaults; re-discover at a pinned commit for full evidence')

    def test_8_the_policy_is_versioned_and_states_its_own_rule(self):
        self.assertEqual(validity.NODE_VALIDITY_POLICY['version'], 1)
        self.assertIn('verification curl', validity.NODE_VALIDITY_POLICY['rule'])
        self.assertIn('explicit gap', validity.NODE_VALIDITY_POLICY['rule'])


if __name__ == '__main__':
    unittest.main()
