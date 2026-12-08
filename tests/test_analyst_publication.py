"""Verify the real Studio publication, fixture service reads and durable case loop."""
from contextlib import closing
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from analyst_agent.monitor import store
from analyst_agent.monitor.__main__ import assess
from analyst_agent.monitor.policy import BREACH, RISK, TRACK, Policy, instant, stamp
from owe.engine import Engine
from owe.journey_approval import journey_digest
from owe.server import Views


class AnalystPublicationTests(unittest.TestCase):
    def test_publish_restart_and_supervisor_handoff(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            engine = Engine(root)
            self.assertEqual(Views(engine).analyst_monitor(), {'status': 'awaiting_policy'})
            draft = engine.discover()
            proposed = draft['analyst_monitor']
            states = {s['id']: s for s in draft['states']}
            self.assertEqual(proposed['goal_node'], 'document.delivered')
            for span in proposed['escalation_nodes']:
                self.assertTrue(states[span['to_node']]['escalation_node'])
                self.assertEqual(span['p50_s'], draft['monitor_span_p50_s'][span['from_node']][span['to_node']])
            for node in states:
                self.assertTrue(engine.approve_node(node, checks=dict(evidence=1, timing=1, recovery=1))['ok'])
            engine.save_journey()
            engine.approve('First reviewer')
            before = journey_digest(draft)
            changed = deepcopy(proposed)
            changed['customer_sla']['risk_window_s'] = changed['customer_sla']['approved_sla_s']
            # Slower pending captures historically miss this checkpoint.
            first = changed['escalation_nodes'][0]
            capture = changed['node_info'][0]
            first['approved_sla_s'] = capture['p50_s'] + 3
            capture['pending_after_p50_s'] = capture['p50_s'] + 10
            engine.save_journey(changed, before)
            with self.assertRaisesRegex(ValueError, 'changed'):
                engine.save_journey(proposed, before)
            self.assertFalse(engine.publish()['ok'])
            self.assertTrue(engine.approve('Final reviewer')['ok'])
            published = engine.publish()['version']
            policy = Policy(published['analyst_policy'])
            self.assertIn('Final reviewer', policy.approval['reviewer'])
            self.assertEqual(policy.version, published['id'])
            self.assertEqual(policy.journey, draft['journey_id'])
            self.assertTrue(published['analyst_policy']['fixture_only'])
            self.assertEqual(published['index']['payment.captured']['recovery_curl'], states['payment.captured']['recovery_curl'])
            with closing(store.connect(root / 'analyst_cases.sqlite3')) as db:
                first_count = db.execute('select count(*) from history').fetchone()[0]
                self.assertGreater(first_count, 0)
                inbox = list(store.inbox(db))
                self.assertTrue(inbox)
                for packet in inbox:
                    self.assertIn(packet['classification'], ('SLA Breached', 'SLA Breach Risk'))
                    self.assertIn(packet['node_id'], published['index'])
                    self.assertIn(packet['next_check']['escalation_node_id'], {s.id for s in policy.spans})
                closed = db.execute("select latest from runs where json_extract(latest, '$.state')='closed'").fetchone()
                self.assertIsNotNone(closed)
                self.assertIsNone(json.loads(closed[0])['next_check_at'])
                start = instant('2026-12-05T00:00:00Z')
                ref = 'b' * 64
                instance = dict(case_ref=ref, started_at=stamp(start))
                for offset, expected in ((0, TRACK), (capture['p50_s'] + 1, RISK), (first['approved_sla_s'], BREACH)):
                    now = start + timedelta(seconds=offset)
                    def pending(api, case):
                        return dict(case_ref=case, node_id=api, observed_at=stamp(now), state='pending')
                    result = assess(db, policy, instance, pending, lambda: now)
                    self.assertEqual(result['classification'], expected)
                    if expected == TRACK:
                        self.assertIsNone(result['case_id'])
                        continue
                    packet = next(p for p in store.inbox(db) if p['case_ref'] == ref)
                    self.assertEqual(packet['node_id'], result['node_id'])
                    self.assertIn(packet['node_id'], published['index'])
                history = db.execute('select classification from assessment_history where case_ref=? order by generation',
                                     (ref,)).fetchall()
                self.assertEqual([r[0] for r in history], [TRACK, RISK, BREACH])
                monitor = Views(engine).analyst_monitor()
                self.assertEqual(monitor['status'], 'monitoring')
                self.assertEqual(monitor['policy'], published['analyst_policy'])
                self.assertEqual(monitor['checks'], first_count + 3)
                self.assertEqual(monitor['handoffs'], len(list(store.inbox(db))))
                self.assertTrue(any(r['classification'] == BREACH and r['pending_handoff']
                                    for r in monitor['examples']))
                store.acknowledge(db, packet['case_id'], packet['revision'])
                self.assertEqual(Views(engine).analyst_monitor()['handoffs'], monitor['handoffs'] - 1)
                restarted = Engine(root)
                restarted.step(15)
                self.assertGreater(db.execute('select max(generation) from history').fetchone()[0], 1)

    def test_on_time_checkpoints_suppress_demo_recovery(self):
        with TemporaryDirectory() as tmp:
            engine = Engine(Path(tmp))
            draft = engine.discover()
            settings = deepcopy(draft['analyst_monitor'])
            for span in settings['escalation_nodes']:
                span['approved_sla_s'] = 86400
            for state in draft['states']:
                self.assertTrue(engine.approve_node(state['id'], checks=dict(evidence=1, timing=1, recovery=1))['ok'])
            engine.save_journey(settings)
            self.assertTrue(engine.approve()['ok'])
            self.assertTrue(engine.publish()['ok'])
            engine.step(1)
            self.assertFalse(any(r['overdue'] for r in engine.runs.values()))
            self.assertTrue(any(r['status'] == 'exception' for r in engine.runs.values()))
            self.assertEqual(engine.attention_runs(), [])
            self.assertFalse(engine.assignments)
            self.assertFalse(engine.notifications)
            self.assertEqual(Views(engine).analyst_monitor()['handoffs'], 0)

    def test_bad_handoff_cannot_enter_saved_draft(self):
        with TemporaryDirectory() as tmp:
            engine = Engine(Path(tmp))
            draft = engine.discover()
            before = journey_digest(draft)
            for mutate in (lambda s: s['node_info'][0].update(node_api='https://example.invalid'),
                           lambda s: s['node_info'][1].update(from_node=s['start_node']),
                           lambda s: s.update(activate=True),
                           lambda s: s['escalation_nodes'][0].update(to_node='document.sent')):
                settings = deepcopy(draft['analyst_monitor'])
                mutate(settings)
                with self.assertRaises(ValueError):
                    engine.save_journey(settings)
                self.assertEqual(journey_digest(draft), before)
