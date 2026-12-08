import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tests import demo_env  # Set hermetic settings before importing OWE.

from domains.auto import vahan_recovery as vr
from domains.auto import vahan_sim as sim


class Rig:
    def __init__(self, n):
        self.policies = [f'SIM2026{i:04d}/00' for i in range(1, n + 1)]
        self.sim = sim.Sim(self.policies)
        self.httpd = self.sim.server()
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        host = f'127.0.0.1:{self.httpd.server_address[1]}'
        self.transport = vr.HttpTransport(f'http://{host}', f'http://{host}', {host})
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(vr, 'RUNS', Path(self.tmp.name))
        self.patch.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.patch.stop()
        self.tmp.cleanup()


class VahanRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(9)
        self.addCleanup(self.rig.close)

    def plan(self):
        return vr.plan(sim.replay_rows(self.rig.policies), run_id='T')

    def test_only_five_policies_are_ever_recovered(self):
        run_id, run_dir, tasks, rejected, overflow = self.plan()
        self.assertEqual((len(tasks), overflow), (5, 4))
        data, _ = vr.execute(run_id, vr.plan_digest(tasks), self.rig.transport, approver='t', interval=0)
        self.assertEqual(len(self.rig.sim.recovery_calls), 5)
        self.assertTrue(data['complete'])

    def test_doer_refuses_more_than_the_cap_even_if_approved(self):
        tasks = [dict(id=f'T-{i}', policy_number=p, policy_ref=vr.ref(p), endpoint='X', failed_at='', ) for i, p in enumerate(self.rig.policies[:6])]
        with self.assertRaises(vr.Refused):
            vr.run_doer(tasks, vr.approve(tasks, 't'), self.rig.transport, self.rig.tmp.name)
        self.assertEqual(self.rig.sim.recovery_calls, [])

    def test_changed_batch_invalidates_the_approval(self):
        run_id, run_dir, tasks, *_ = self.plan()
        with self.assertRaises(vr.Refused):
            vr.execute(run_id, 'deadbeefdeadbeef', self.rig.transport, approver='t', interval=0)
        approval = vr.approve(tasks, 't')
        with self.assertRaises(vr.Refused):
            vr.run_doer(tasks[:4], approval, self.rig.transport, run_dir)
        self.assertEqual(self.rig.sim.recovery_calls, [])

    def test_second_execution_does_not_resend(self):
        run_id, run_dir, tasks, *_ = self.plan()
        digest = vr.plan_digest(tasks)
        vr.execute(run_id, digest, self.rig.transport, approver='t', interval=0)
        data, _ = vr.execute(run_id, digest, self.rig.transport, approver='t', interval=0)
        self.assertEqual(len(self.rig.sim.recovery_calls), 5)
        self.assertEqual({r['outcome'] for r in data['rows']}, {'skipped_idempotent'})

    def test_doer_abstains_when_status_is_not_failure(self):
        run_id, run_dir, tasks, *_ = self.plan()
        self.rig.sim.status[tasks[0]['policy_number']] = 'UPLOADED'
        data, _ = vr.execute(run_id, vr.plan_digest(tasks), self.rig.transport, approver='t', interval=0)
        self.assertEqual(data['rows'][0]['outcome'], 'abstained')
        self.assertNotIn(tasks[0]['policy_number'], self.rig.sim.recovery_calls)
        self.assertFalse(data['complete'])

    def test_a_request_alone_is_not_proof(self):
        run_id, run_dir, tasks, *_ = self.plan()
        self.rig.sim.status[tasks[0]['policy_number']] = 'FAILURE'
        original = self.rig.sim.reads_after_recovery
        class Stuck(dict):
            def __setitem__(s, k, v): pass
        self.rig.sim.reads_after_recovery = Stuck()      # the service never moves the policy on
        data, _ = vr.execute(run_id, vr.plan_digest(tasks), self.rig.transport, approver='t', interval=0, polls=2)
        self.assertEqual({r['outcome'] for r in data['rows']}, {'still_failing'})
        self.assertFalse(data['complete'])

    def test_hosts_are_allow_listed_and_live_is_off_by_default(self):
        with self.assertRaises(vr.Refused):
            vr.HttpTransport('https://example.com', 'https://example.com', {'maverick-prod.live.acko.com'}).recover('A/00')
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OWE_VAHAN_RECOVERY_LIVE', None)
            with self.assertRaises(vr.Refused):
                vr.live_transport()

    def test_analyst_rejects_stale_flagged_and_ambiguous_rows(self):
        eligible, rejected = vr.analyst(sim.replay_rows(self.rig.policies))
        self.assertEqual(len(eligible), 9)
        self.assertEqual(len(rejected), 4)
        self.assertTrue(any('last 7 days' in r['reason'] for r in rejected))

    def test_outputs_never_contain_policy_numbers(self):
        run_id, run_dir, tasks, *_ = self.plan()
        vr.execute(run_id, vr.plan_digest(tasks), self.rig.transport, approver='t', interval=0)
        for name in ('tracker.html', 'tracker.json', 'plan.json', 'ledger.jsonl'):
            self.assertNotIn('SIM2026', (run_dir / name).read_text(), name)
        self.assertEqual(oct((run_dir / 'tasks.private.json').stat().st_mode & 0o777), '0o600')


if __name__ == '__main__':
    unittest.main()


class VahanApiTest(unittest.TestCase):
    def setUp(self):
        from owe import vahan_api
        self.api = vahan_api
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(vr, 'RUNS', Path(self.tmp.name))
        self.patch.start()
        self.addCleanup(lambda: (self.patch.stop(), self.tmp.cleanup()))

    def test_wrong_digest_never_starts_a_run(self):
        view = self.api.plan('simulation')
        run = view['plan']['run_id']
        with self.assertRaises(vr.Refused):
            self.api.execute(dict(run_id=run, digest='wrong', approver='t'))
        self.assertFalse((Path(self.tmp.name) / run / 'ledger.jsonl').exists())
        self.assertFalse(view['tracker']['running'])

    def test_approver_is_required(self):
        run = self.api.plan('simulation')['plan']['run_id']
        with self.assertRaises(vr.Refused):
            self.api.execute(dict(run_id=run, digest=self.api.vr.view(run)['plan']['digest'], approver=' '))

    def test_live_needs_flag_and_typed_confirmation(self):
        run = self.api.plan('simulation')['plan']['run_id']
        meta = json.loads((Path(self.tmp.name) / run / 'plan.json').read_text())
        meta['source'] = 'bigquery'                       # pretend this run came from BigQuery
        (Path(self.tmp.name) / run / 'plan.json').write_text(json.dumps(meta))
        digest = meta['digest']
        with self.assertRaises(vr.Refused):               # no confirmation phrase
            self.api.execute(dict(run_id=run, digest=digest, approver='t'))
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('OWE_VAHAN_RECOVERY_LIVE', None)
            with self.assertRaises(vr.Refused):           # phrase given but live switched off
                self.api.execute(dict(run_id=run, digest=digest, approver='t', confirm='RECOVER 5'))

    def test_preflight_is_read_only(self):
        run = self.api.plan('simulation')['plan']['run_id']
        out = self.api.preflight(dict(run_id=run))
        self.assertTrue(out['all_failure'])
        self.assertFalse((Path(self.tmp.name) / run / 'ledger.jsonl').exists())

    def test_status_reader_accepts_wrapped_shapes_but_requires_exact_policy(self):
        self.assertEqual(vr.status_of({'data': {'iibStatus': {'policyNumber': 'A/00', 'status': 'FAILURE'}}}, 'A/00'), 'FAILURE')
        self.assertIsNone(vr.status_of({'iib_status': {'policy_number': 'A/01', 'status': 'FAILURE'}}, 'A/00'))


class NoRepeatTest(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(9)
        self.addCleanup(self.rig.close)

    def test_next_batch_never_repeats_an_attempted_policy(self):
        _, _, first, _, _ = vr.plan(sim.replay_rows(self.rig.policies), run_id='A', source='bigquery')
        vr.execute('A', vr.plan_digest(first), self.rig.transport, approver='t', interval=0)
        _, _, second, rejected, overflow = vr.plan(sim.replay_rows(self.rig.policies), run_id='B', source='bigquery')
        self.assertEqual({t['policy_ref'] for t in first} & {t['policy_ref'] for t in second}, set())
        self.assertEqual(len(second), 4)                    # 9 eligible - 5 attempted
        self.assertTrue(any('never repeated' in r['reason'] for r in rejected))
        vr.execute('B', vr.plan_digest(second), self.rig.transport, approver='t', interval=0)
        self.assertEqual(len(self.rig.sim.recovery_calls), 9)
        self.assertEqual(len(set(self.rig.sim.recovery_calls)), 9)          # nobody was sent twice

    def test_doer_refuses_a_policy_attempted_in_another_run(self):
        _, _, first, _, _ = vr.plan(sim.replay_rows(self.rig.policies), run_id='A', source='bigquery')
        vr.execute('A', vr.plan_digest(first), self.rig.transport, approver='t', interval=0)
        sent = len(self.rig.sim.recovery_calls)
        # a different run that (wrongly) contains the same policies: the global ledger still blocks the re-send
        tasks, _ = vr.supervise(vr.analyst(sim.replay_rows(self.rig.policies))[0])
        out = vr.run_doer(tasks, vr.approve(tasks, 't'), self.rig.transport, vr.RUNS / 'A', interval=0, global_ledger=vr.attempts_file())
        self.assertEqual(len(self.rig.sim.recovery_calls), sent)
        self.assertTrue(all(r['outcome'] == 'skipped_idempotent' for r in out))

    def test_simulation_stays_repeatable(self):
        for run in ('S1', 'S2'):
            self.rig.sim.status = {p: 'FAILURE' for p in self.rig.policies}      # the app starts fresh services each run
            self.rig.sim.reads_after_recovery.clear()
            _, _, tasks, _, _ = vr.plan(sim.replay_rows(self.rig.policies), run_id=run, source='simulation')
            data, _ = vr.execute(run, vr.plan_digest(tasks), self.rig.transport, approver='t', simulated=True, interval=0)
            self.assertTrue(data['complete'], run)
        self.assertFalse(vr.attempts_file().exists())
