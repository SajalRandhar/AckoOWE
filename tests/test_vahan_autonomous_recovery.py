"""One isolated Vahan test using the real Analyst, Supervisor, Doer, and fixture bus."""
from contextlib import closing
from hashlib import sha256
import heapq
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests import demo_env  # pin hermetic fixture settings before importing OWE

from analyst_agent.monitor import store
from analyst_agent.monitor.policy import BREACH
from owe.engine import Engine
from owe.skills.journey_mapping.agent import draft_journey
from owe.world import Order


PREPARED = 'vahan.upload_prepared'
SUBMITTED = 'vahan.upload_submitted'
VISIBLE = 'customer.status_visible'
PATH = [
    'customer.action_initiated', 'policy.details_ready', PREPARED, SUBMITTED,
    'vahan.response_received', 'vahan.policy_update_confirmed', VISIBLE,
]


class VahanAutonomousRecoveryTest(unittest.TestCase):
    def test_one_stuck_upload_recovers_after_analyst_handoff(self):
        with TemporaryDirectory() as tmp, patch('owe.engine.WARMUP_MIN', 0):
            engine = Engine(Path(tmp))
            engine.world.rate = 0
            engine.settings.update(auto_code_fix=False, demo_specialists=False)
            self.publish_fixture(engine)

            order = Order('MTR-24001', 'Synthetic Vahan case', '', 0, 'car', 'card', 0,
                          'verified', True, 'Bengaluru', 'web', engine.now)
            engine.world.orders[order.id] = order
            engine.world.deliver('policy.issued', order.id)
            for _ in range(2):
                engine.step(engine.world.queue[0][0] - engine.now)

            run = engine.runs[order.id]
            self.assertEqual(run['state'], PREPARED)
            # Reproduce one dropped bus delivery. Every subsequent action uses the real fixture.
            _, _, dropped_topic, dropped_order, _ = heapq.heappop(engine.world.queue)
            self.assertEqual((dropped_topic, dropped_order), ('vahan.submit_requested', order.id))
            self.assertFalse(engine.assignments)

            for _ in range(16):
                engine.step(0.25)
                if engine.assignments:
                    break
            self.assertEqual(len(engine.assignments), 1)
            assignment = next(iter(engine.assignments.values()))
            self.assertEqual(assignment['executor'], 'doer')
            self.assertEqual(assignment['status'], 'awaiting_proof')
            self.assertEqual(run['state'], PREPARED)
            self.assertEqual(len(assignment['receipts']), 1)
            self.assertIsNone(assignment.get('proof'))

            ref = sha256(order.id.encode()).hexdigest()
            journey_id = engine.journey['id']
            with closing(store.connect(engine.dir / 'analyst_cases.sqlite3', 'fixture')) as db:
                breach, = list(store.inbox(db))
                self.assertEqual(breach['case_ref'], ref)
                self.assertEqual(breach['classification'], BREACH)
                self.assertEqual(breach['node_id'], SUBMITTED)
                self.assertTrue(any(d['from_node'] == PREPARED and d['to_node'] == SUBMITTED
                                    and d['label'] == BREACH for d in breach['deadlines']))

                engine.fast_forward(15)
                final = json.loads(store.read_run(db, journey_id, ref)['latest'])
                self.assertIn(final['state'], ('fulfilled', 'fulfilled_late'))
                self.assertIn(VISIBLE, final['milestones'])
                self.assertEqual(list(store.inbox(db)), [])

            self.assertEqual(run['status'], 'completed')
            self.assertEqual([event['state'] for event in run['history']], PATH)
            self.assertEqual(assignment['status'], 'verified')
            self.assertEqual(assignment['proof']['state'], SUBMITTED)
            self.assertGreater(assignment['proof']['t'], assignment['acted_t'])
            self.assertTrue(assignment['proof']['table'].startswith('fixture.'))
            self.assertEqual(len(engine.world.orders), 1)
            self.assertEqual(len(engine.assignments), 1)
            self.assertEqual(len(assignment['receipts']), 1)
            print(json.dumps({
                'fixture_case': order.id,
                'analyst_case': breach['case_id'],
                'analyst': breach['classification'],
                'stuck_at': PREPARED,
                'expected_next': SUBMITTED,
                'doer_assignment': assignment['id'],
                'doer_action': assignment['action'],
                'doer_attempts': len(assignment['receipts']),
                'proof_event': assignment['proof']['event'],
                'proof_state': assignment['proof']['state'],
                'proof_source': assignment['proof']['table'],
                'minutes_stuck_before_action': round(assignment['acted_t'] - run['history'][2]['t'], 3),
                'minutes_from_action_to_customer_visibility': round(run['completed'] - assignment['acted_t'], 3),
                'outcome': final['state'],
                'final_node': run['state'],
                'customer_visible_event': run['history'][-1]['event'],
            }, sort_keys=True))

    def publish_fixture(self, engine):
        # Map the pinned, deployed synthetic service. The separate Casebook
        # candidate publication gate is exercised by the existing validity suite.
        read = lambda *args: engine._tool_case_read('acko-rto-vahan', *args)
        intent = 'Synthetic policy status becomes visible after the Vahan upload.'
        candidate, mapping = engine.run_skill(
            'journey-mapping', intent=intent, sha=engine.vahan_runtime.sha,
            case_services=['acko-rto-vahan'],
            handoff={'case': 'fixture-case', 'states': {node: {} for node in PATH}},
        )
        self.assertFalse(candidate['publishable'])
        draft = draft_journey(read, engine.vahan_runtime.sha, [], engine.now, intent,
                              service='acko-rto-vahan', hosts=engine.hosts.view())
        self.assertTrue(all(node['verification_curl']['host_tier'] == 'fixture'
                            for node in draft['states']))
        draft.update(journey_id='vahan-recovery-test', journey_name='Vahan recovery fixture',
                     status='draft', edits=[], monitor_fixture_only=True,
                     decision=mapping.decisions[-1]['id'])
        engine.journey.update(id=draft['journey_id'], name=draft['journey_name'], intent=draft['intent'], draft=draft)
        engine.edit_draft(PREPARED, {'sla_min': 1, 'recovery_automation': 'ai_agent'})
        engine.edit_draft(SUBMITTED, {'escalation_node': True})
        draft['analyst_monitor'] = dict(
            start_node=PATH[0], start_node_api='fixture_vahan_starts', goal_node=VISIBLE,
            max_evidence_age_s=60,
            node_info=[dict(node_id=target, from_node=source, node_api=target, risk_window_s=0,
                            approved_sla_s=60 if source == PREPARED else 720,
                            owner='Doer Agent' if source == PREPARED else 'Human Ticket')
                       for source, target in zip(PATH, PATH[1:])],
            escalation_nodes=[dict(id='vahan_submission', from_node=PREPARED, to_node=SUBMITTED,
                                   approved_sla_s=60, risk_window_s=0, next_deadline_s=30,
                                   owner='Doer Agent')],
            customer_sla=dict(approved_sla_s=1200, risk_window_s=0, owner='Human Ticket'),
        )
        for node in draft['states']:
            approved = engine.approve_node(node['id'], who='Fixture reviewer',
                                           checks=dict(evidence=True, timing=True, recovery=True))
            self.assertTrue(approved['ok'], approved)
        self.assertTrue(engine.save_journey()['ok'])
        approved = engine.approve(who='Fixture reviewer')
        self.assertTrue(approved['ok'], approved)
        published = engine.publish()
        self.assertTrue(published['ok'], published)
        self.assertTrue(published['version']['analyst_policy']['fixture_only'])
