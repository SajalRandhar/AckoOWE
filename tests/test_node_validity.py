"""Node validity policy v1 and the case-journey binding to the vahan fixture source.

The owner-confirmed rule: a journey node is operational only with a bound proof
signal and a composed verification curl — "practical, not just human-sensible".
Unbound steps stay visible as explicit gaps, but the approval gate refuses them.
"""
import shutil
import tempfile
import unittest
from pathlib import Path

import demo_env  # hermetic env; must precede any owe import

from owe.engine import Engine
from owe.skills.journey_mapping import curls, validity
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
        self.assertTrue(rc['value'].endswith('/redrive'))
        self.assertIn('topic', rc['value'], 'the re-drive names the internal command it re-sends')
        self.assertEqual(rc['tier'], 'candidate')
        self.assertIn('/vahan/auth/token', rc['note'],
                      'the recovery curl names the API that issues its bearer token')
        term = self.ids['customer.status_visible']
        self.assertEqual((term['recovery_curl'] or {}).get('tier'), 'gap',
                         'a terminal has no recovery action: documented, never guessed')
        self.assertTrue(term['validity']['valid'], 'validity needs the verification curl, not a recovery action')

    def test_5_the_gate_refuses_gap_nodes_and_keeps_bound_nodes_approvable(self):
        mixed = {'case': 'c-mixed', 'problem': {'journey': 'Made up journey (auto): a → b', 'title': 'Made up'},
                 'states': {'madeup.step': {'status': 'gap', 'sources': [],
                                            'gap': {'missing': 'No such step exists in any source.'}},
                            'vahan.upload_submitted': {'status': 'gap', 'sources': []}}}
        draft = self.e.discover('A made-up journey', handoff=mixed)
        states = {s['id']: s for s in draft['states']}
        self.assertFalse(states['madeup.step']['validity']['valid'])
        self.assertIn('No such step exists in any source.',
                      states['madeup.step']['validity']['definition'], 'the case gap note survives verbatim')
        # saving a gap node stays allowed: the configuration is staged, approval is the gate
        self.assertTrue(self.e.save_node('madeup.step')['ok'])
        out = self.e.approve_node('madeup.step', checks=dict(evidence=1, timing=1, recovery=1))
        self.assertFalse(out['ok'])
        self.assertTrue(out['errors'][0].startswith('Gap —'), out['errors'][0])
        # the bound node in the same draft is operational and approves
        self.assertTrue(self.e.approve_node('vahan.upload_submitted', checks=dict(evidence=1, timing=1, recovery=1))['ok'])
        # the publisher refuses the journey while a non-operational node exists
        errors = validate_journey(draft)
        self.assertTrue(any('not an operational node' in x for x in errors), errors)

    def test_6_unbound_case_drafts_stay_explicit_gaps(self):
        lost = {'case': 'c-lost', 'problem': {'journey': 'Unknown journey (auto): a → b'},
                'states': {'nothing.known': {'status': 'gap', 'sources': []},
                           'also.unknown': {'status': 'gap', 'sources': []}}}
        draft = self.e.discover('Unknown journey', handoff=lost)
        self.assertTrue(all(not s['validity']['valid'] for s in draft['states']))
        self.assertFalse(draft['publishable'])
        self.assertNotIn('case_binding', draft)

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
