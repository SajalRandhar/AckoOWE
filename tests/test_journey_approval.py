"""Approval receipts must bind the exact current journey configuration."""
import tempfile
import unittest
from pathlib import Path

from owe.engine import Engine
from owe.journey_approval import unapproved_nodes


class JourneyApprovalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = Engine(Path(self.tmp.name), fresh=True)
        self.draft = self.engine.discover()

    def tearDown(self):
        self.tmp.cleanup()

    def approve_all_nodes(self):
        for node in self.draft['states']:
            self.assertTrue(self.engine.save_node(node['id'])['ok'])
            self.assertTrue(self.engine.approve_node(node['id'], checks=dict(evidence=1, timing=1, recovery=1))['ok'])

    def test_each_node_precedes_journey_and_publish_is_separate(self):
        self.assertEqual(set(unapproved_nodes(self.draft)), {s['id'] for s in self.draft['states']})
        self.assertFalse(self.engine.approve()['ok'])
        self.assertFalse(self.engine.publish()['ok'])
        self.approve_all_nodes()
        saved = self.engine.save_journey()
        self.assertTrue(saved['ok'])
        self.assertEqual(self.engine.journeybook[0]['status'], 'saved_draft')
        self.assertTrue(self.engine.approve()['ok'])
        self.assertEqual(self.engine.journeybook[0]['status'], 'approved')
        self.assertIsNone(self.engine.active_version())
        self.assertTrue(self.engine.publish()['ok'])
        self.assertEqual(self.engine.journeybook[0]['status'], 'published')
        self.assertIsNotNone(self.engine.active_version())

    def test_edit_invalidates_node_and_journey_approvals(self):
        self.approve_all_nodes()
        self.engine.save_journey()
        self.engine.approve()
        self.engine.edit_draft('payment.captured', {'owner': 'Payments Operations'})
        self.assertIn('payment.captured', unapproved_nodes(self.draft))
        self.assertIsNone(self.draft['journey_approval'])
        self.assertFalse(self.engine.publish()['ok'])
        self.assertFalse(self.engine.approve()['ok'])

    def test_publisher_rejects_stale_receipt_even_when_called_directly(self):
        self.approve_all_nodes()
        self.engine.save_journey()
        approval = self.engine.approve()['approval']
        self.draft['states'][0]['clock_start'] = 'changed after approval'
        out, _ = self.engine.run_skill('publisher', draft=self.draft,
                                       approval=self.engine.ledger.get(approval['id']))
        self.assertFalse(out['ok'])
        self.assertTrue(any('approval' in x.lower() for x in out['errors']))

    def test_p50_has_units_and_tiers_are_recommendations(self):
        state = next(s for s in self.draft['states'] if s['id'] == 'payment.captured')
        self.assertEqual(state['sla_min'], state['stats']['p50'])
        self.assertIn(state['sla_unit'], ('seconds', 'minutes', 'days'))
        self.assertEqual(state['guardrail']['tier'], 'autonomous')
        self.assertTrue(all(s['guardrail']['tier'] in ('autonomous', 'assisted', 'restricted')
                            for s in self.draft['states']))
        self.assertTrue(state['owner_candidates'])

    def test_saved_journey_and_node_status_survive_restart(self):
        node = self.draft['states'][0]
        self.engine.save_node(node['id'])
        saved = self.engine.save_journey()
        restarted = Engine(Path(self.tmp.name))
        self.assertEqual(restarted.journey['draft']['states'][0]['draft_status'], 'saved')
        self.assertEqual(restarted.journeybook[0]['id'], saved['id'])
        self.assertEqual(restarted.journeybook[0]['version'], 1)

    def test_casebook_handoffs_save_distinct_candidate_journeys(self):
        def handoff(name, lob):
            return {'case': name, 'problem': {'journey': name, 'lob': lob}, 'states': {
                'payment.initiated': {'status': 'gap', 'sources': []},
                'policy.issued': {'status': 'partial', 'sources': [{'kind': 'table', 'ref': 'candidate'}]},
            }}
        first = self.engine.discover('Map health issuance', handoff=handoff('Health retail issuance', 'health'))
        self.assertFalse(first['publishable'])
        self.assertEqual(first['states'], [])
        self.assertTrue(any('policy.issued' in gap for gap in first['source_gaps']))
        a = self.engine.save_journey()
        second = self.engine.discover('Map travel issuance', handoff=handoff('Travel retail issuance', 'travel'))
        self.assertEqual(second['states'], [])
        b = self.engine.save_journey()
        self.assertNotEqual(a['id'], b['id'])
        self.assertNotEqual(first['journey_id'], second['journey_id'])
        self.assertEqual([x['name'] for x in self.engine.journeybook[-2:]],
                         ['Health retail issuance', 'Travel retail issuance'])
        self.assertFalse(self.engine.publish()['ok'])


if __name__ == '__main__':
    unittest.main()


class GuardrailRubricTests(unittest.TestCase):
    """Risky, money, high-stake and customer-facing nodes keep a human in the loop."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = Engine(Path(self.tmp.name), fresh=True)
        self.draft = self.engine.discover()

    def tearDown(self):
        self.tmp.cleanup()

    def test_every_node_has_a_floor_and_tier_meets_it(self):
        from owe.guardrail_rubric import RANK
        for st in self.draft['states']:
            g = st['guardrail']
            self.assertIn(g['floor'], RANK, st['id'])
            self.assertGreaterEqual(RANK[g['tier']], RANK[g['floor']], st['id'])
            self.assertTrue(g['rubric'], st['id'])

    def test_manager_may_override_the_floor_and_it_is_recorded(self):
        from owe.guardrail_rubric import override as rubric_override
        from owe.skills.publisher.agent import validate as validate_journey
        # policy v2: the floor is a recommendation — any tier may be picked, even below it
        bare = next(s for s in self.draft['states'] if s['guardrail']['floor'] == 'restricted'
                    and s['kind'] in ('step', 'exception', 'start') and not (s['recovery_curl'] or {}).get('value'))
        self.engine.edit_draft(bare['id'], {'tier': 'assisted'})
        g = bare['guardrail']
        self.assertEqual(g['tier'], 'assisted')
        ov = g.get('override') or {}
        self.assertEqual(ov.get('floor'), 'restricted', 'the override records the floor it beats')
        self.assertIn('Journey Manager override', ov.get('note', ''))
        self.assertIn('override', (g.get('reason') or ''), 'the node states the override in its reason')
        # autonomy needs something to run: a node with no recovery action is refused
        with self.assertRaises(PermissionError):
            self.engine.edit_draft(bare['id'], {'tier': 'autonomous'})
        # a restricted-floor node that has a recovery action may be granted autonomy, recorded
        armed = next(s for s in self.draft['states'] if s['guardrail']['floor'] == 'restricted'
                     and s['kind'] in ('step', 'exception', 'start') and (s['recovery_curl'] or {}).get('value'))
        self.engine.edit_draft(armed['id'], {'tier': 'autonomous'})
        self.assertEqual(armed['guardrail']['tier'], 'autonomous')
        self.assertEqual(armed['guardrail']['override']['floor'], 'restricted')
        # the publisher accepts a recorded override and refuses a looser tier without one
        self.assertFalse([x for x in validate_journey(self.draft) if 'looser than the code-evidence floor' in x])
        armed['guardrail'].pop('override')
        self.assertTrue([x for x in validate_journey(self.draft) if 'looser than the code-evidence floor' in x])
        armed['guardrail']['override'] = rubric_override('autonomous', armed['guardrail'])
        # tightening back to the floor clears the override
        self.engine.edit_draft(armed['id'], {'tier': 'restricted'})
        self.assertIsNone(armed['guardrail'].get('override'))
        # the rubric still computes honest floors from code evidence
        self.assertIsNone(rubric_override('restricted', dict(floor='restricted', rubric=['money'])))
        self.assertEqual(rubric_override('autonomous', dict(floor='restricted', rubric=['money']))['floor'], 'restricted')

    def test_manager_can_make_a_node_stricter(self):
        auto = next((s for s in self.draft['states'] if s['guardrail']['tier'] == 'autonomous'), None)
        if auto:
            self.engine.edit_draft(auto['id'], {'tier': 'restricted'})
            self.assertEqual(auto['guardrail']['tier'], 'restricted')

    def test_keyword_rules(self):
        from owe.guardrail_rubric import assess
        self.assertEqual(assess(dict(tier='autonomous', rubric=['idempotent'], topic='refund.requested'))['tier'], 'restricted')
        self.assertEqual(assess(dict(tier='autonomous', rubric=['idempotent'], topic='kyc.recheck'))['tier'], 'restricted')
        self.assertEqual(assess(dict(tier='autonomous', rubric=['idempotent'], calls=['comms.email']))['tier'], 'assisted')
        self.assertEqual(assess(dict(tier='autonomous', rubric=['idempotent'], topic='policy.issue_requested'))['tier'], 'autonomous')

    def test_approval_needs_review_checks(self):
        st = self.draft['states'][0]
        out = self.engine.approve_node(st['id'])
        self.assertFalse(out['ok'])
        self.assertIn('review check', out['errors'][0])
        self.assertTrue(self.engine.approve_node(st['id'], checks=dict(evidence=1, timing=1, recovery=1))['ok'])
