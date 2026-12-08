"""Exercise the Studio approval, SQLite checkpoint and granular demo recovery together."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from analyst_agent.monitor import store
from owe.engine import Engine
from owe.fixture_recovery import proposed
from owe.journey_approval import node_digest


class GranularRecovery(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.engine = Engine(Path(tmp.name))
        self.engine.settings['auto_code_fix'] = False
        self.engine.discover()

    def node(self, sid):
        return next(s for s in self.engine.journey['draft']['states'] if s['id'] == sid)

    def publish(self):
        e = self.engine
        for node in e.journey['draft']['states']:
            self.assertTrue(e.approve_node(node['id'], checks=dict(evidence=True, timing=True, recovery=True))['ok'])
        self.assertTrue(e.save_journey()['ok'])
        self.assertTrue(e.approve()['ok'])
        published = e.publish()
        self.assertTrue(published['ok'], published)
        e.supervise()
        return published['version']

    def test_configured_operator_inputs_remain_pinned_to_one_granular_assignment(self):
        e, sid = self.engine, 'payment.captured'
        config = deepcopy(self.node(sid)['recovery_request'])
        config['inputs'] = {'order_id': {'source': 'operator'},
                            'topic': {'source': 'constant', 'value': 'policy.issue_requested'}}
        e.edit_draft(sid, dict(escalation_node=False, recovery_automation='ai_agent', recovery_request=config))
        first = self.publish()
        self.assertFalse(first['index'][sid]['escalation_node'])
        held = [a for a in e.assignments.values() if a['recovery_node_id'] == sid]
        self.assertGreaterEqual(len(held), 2)
        a, other = held[:2]
        self.assertEqual(a['status'], 'awaiting_inputs')
        self.assertEqual(a['escalation_node_id'], 'document.delivered')
        with closing(store.connect(e.dir / 'analyst_cases.sqlite3')) as db:
            packet = next(p for p in store.inbox(db) if p['case_id'] == a['case_id'])
            self.assertEqual(packet['progress_node_id'], sid)
            self.assertEqual(packet['escalation_node_id'], a['escalation_node_id'])
            self.assertEqual(packet['next_check']['node_id'], a['escalation_node_id'])
            self.assertTrue(all(r['kind'] == 'escalation' for r in packet['deadlines']))
        with patch.object(e.world, 'republish', wraps=e.world.republish) as execute:
            e.supervise()
            e.do()
            execute.assert_not_called()
            self.assertEqual(sum(task['run'] == a['run'] for task in e.assignments.values()), 1)
            with self.assertRaises(ValueError):
                e.supply_recovery_inputs(a['id'], {'order_id': other['run']})
            self.assertFalse(a['receipts'])
        # A new publication changes the default for new cases. This case still needs its v1 inputs.
        e.edit_draft(sid, {'recovery_request': proposed(self.node(sid))})
        second = self.publish()
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual(e.runs[a['run']]['assignment'], a['id'])
        self.assertEqual(a['policy_version'], first['id'])
        self.assertEqual(a['status'], 'awaiting_inputs')
        with patch('socket.socket.connect', side_effect=AssertionError('Unexpected network call')), \
                patch.object(e.world, 'republish', wraps=e.world.republish) as execute:
            e.supply_recovery_inputs(a['id'], {'order_id': a['run']})
            self.assertEqual(a['status'], 'queued')
            e.do()
            self.assertEqual(a['status'], 'awaiting_proof')
            receipt, = a['receipts']
            self.assertEqual(receipt['request']['body'], {'topic': 'policy.issue_requested'})
            self.assertEqual(receipt['request']['path'], f"/ops/orders/{a['run']}/republish")
            self.assertEqual(receipt['request']['mode'], 'fixture')
            self.assertEqual(e._dispatch_doer_recovery(a['id']), receipt)
            execute.assert_called_once_with('policy.issue_requested', a['run'])
            self.assertEqual(other['status'], 'awaiting_inputs')
        e.save()
        reloaded = Engine(e.dir)
        with patch.object(reloaded.world, 'republish') as execute:
            self.assertEqual(reloaded._dispatch_doer_recovery(a['id']), receipt)
            execute.assert_not_called()
        reloaded.step(4)
        again = reloaded.assignments[a['id']]
        self.assertEqual(again['status'], 'verified')
        self.assertEqual(again['proof']['state'], 'policy.issued')
        self.assertGreater(again['proof']['event'], receipt['after_event'])

    def test_assisted_action_waits_for_signoff_and_fresh_evidence(self):
        e, sid = self.engine, 'payment.captured'
        e.edit_draft(sid, {'recovery_automation': 'ai_agent', 'tier': 'assisted'})
        v = self.publish()
        a = next(a for a in e.assignments.values() if a['recovery_node_id'] == sid)
        self.assertEqual(a['status'], 'awaiting_approval')
        with patch.object(e.world, 'republish', wraps=e.world.republish) as execute:
            with self.assertRaisesRegex(ValueError, 'approval'):
                e._dispatch_doer_recovery(a['id'])
            execute.assert_not_called()
            e.approve_action(a['id'], 'Demo reviewer')
            execute.assert_called_once()
            self.assertEqual(a['status'], 'awaiting_proof')
            # Even a previously valid request cannot start an action under an external policy.
            with patch.dict(v['analyst_policy'], fixture_only=False):
                with self.assertRaisesRegex(ValueError, 'fixture policy'):
                    e.recovery_request(a)

    def test_human_first_and_invalid_bindings(self):
        e, sid = self.engine, 'policy.issued'
        node = self.node(sid)
        before = node_digest(node, e.journey['draft']['sha'])
        invalid = deepcopy(node['recovery_request'])
        invalid['inputs']['topic'] = {'source': 'constant', 'value': 'document.send_requested'}
        with self.assertRaises(ValueError):
            e.edit_draft(sid, {'recovery_request': invalid})
        self.assertEqual(before, node_digest(node, e.journey['draft']['sha']))
        config = deepcopy(node['recovery_request'])
        config['inputs']['order_id'] = {'source': 'evidence.order_id'}
        e.edit_draft(sid, {'recovery_request': config})
        self.assertNotEqual(before, node_digest(node, e.journey['draft']['sha']))
        self.publish()
        a = next(a for a in e.assignments.values() if a['recovery_node_id'] == sid)
        self.assertEqual(a['executor'], 'human')
        with self.assertRaises(ValueError):
            e._dispatch_doer_recovery(a['id'])
        with patch.object(e.world, 'republish', wraps=e.world.republish) as execute:
            e.human_complete(a['id'])
            execute.assert_called_once_with('document.generate_requested', a['run'])
        self.assertEqual(a['receipts'][0]['request']['path_params'], {'order_id': a['run']})
