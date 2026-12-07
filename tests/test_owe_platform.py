"""OWE platform tests, including every skill's evals/cases.json.

    python3 -m unittest discover -s tests -t . -v
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from owe.engine import Engine
from owe.skillkit import Context, Ledger, ToolDenied, Toolkit, load_skills, parse_frontmatter
from owe.skills.source_discovery.agent import UnsafeQuery, bindings, load_pack, plan_query

ROOT = Path(__file__).resolve().parents[1]


def evals(name):
    return {c['id']: c['expect'] for c in json.loads((ROOT / 'owe' / 'skills' / name / 'evals' / 'cases.json').read_text())}


class SkillContracts(unittest.TestCase):
    def test_every_skill_has_a_complete_contract_and_evals(self):
        skills = load_skills()
        self.assertGreaterEqual(len(skills), 8)
        for s in skills.values():
            self.assertTrue(s.tools and s.outputs and s.abstains_when, s.name)
            self.assertTrue(s.maintainers, f'{s.name} has no maintainers')
            self.assertTrue((s.path / 'evals' / 'cases.json').exists(), f'{s.name} has no evals')
            self.assertIsNotNone(s.module, f'{s.name} has no agent.py')

    def test_frontmatter_parser(self):
        meta, body = parse_frontmatter('---\nname: x\ntools:\n  - a\n  - b\n---\n# Body')
        self.assertEqual(meta, {'name': 'x', 'tools': ['a', 'b']})
        self.assertEqual(body, '# Body')

    def test_tool_grants_are_enforced_and_audited(self):
        skills, tk, ledger = load_skills(), Toolkit(), Ledger()
        tk.register('git.merge', lambda *a: 'merged', True)
        ctx = Context(skills['doer'], tk, ledger, 0, {})
        with self.assertRaises(ToolDenied):
            ctx.tool('git.merge', 'main')
        self.assertEqual(ledger.items[-1]['outcome'], 'denied')


class SourceDiscovery(unittest.TestCase):
    def test_evals(self):
        ev = evals('source_discovery')
        pack = load_pack()
        src = next(s for s in pack['sources'] if s['id'] == 'payin.audit_log')
        with self.assertRaises(UnsafeQuery):
            plan_query(src, [ev['rejects-pii-column']['column']])
        with self.assertRaises(UnsafeQuery):
            plan_query(dict(id='x', table='d.t'), ['a'])
        plan = plan_query(src, ['context_payment_id', 'activity_type'])
        self.assertIn('timestamp >= @window_start', plan['sql'])
        self.assertEqual(bindings(pack, 'document.sent')[0]['id'], ev['binds-document-sent']['best_source'])

    def test_mongo_connector_is_read_only(self):
        from owe.connectors.sureos_mongo import ReadOnlyViolation, check_pipeline
        check_pipeline([{'$match': {}}, {'$group': {'_id': '$status'}}])
        for bad in ('$out', '$merge'):
            with self.assertRaises(ReadOnlyViolation):
                check_pipeline([{bad: 'x'}])


class EndToEnd(unittest.TestCase):
    """One engine, driven through the whole HLD loop."""

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        cls.e = Engine(cls.dir / 'state', fresh=True)
        cls.draft = cls.e.discover()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_1_mapping_evals(self):
        ev, d = evals('journey_mapping'), self.draft
        ids = {s['id']: s for s in d['states']}
        for sid in ev['states-from-code']['states_include']:
            self.assertIn(sid, ids)
        self.assertEqual(ids[ev['states-from-code']['start']]['kind'], 'start')
        f = ev['dead-end-upi-webhook']['finding']
        self.assertTrue(any(x['kind'] == f['kind'] and x['state'] == f['state'] and x['at']['fn'] == f['fn'] for x in d['findings']))
        self.assertTrue(any(r['file'] == ev['evidence-cites-code']['emitter_file'] for r in ids['payment.captured']['emitters']))
        self.assertEqual(ids['payment.captured']['guardrail']['tier'], 'autonomous')
        self.assertEqual(ids['document.generated']['guardrail']['tier'], 'assisted')

    def test_2_publisher_evals(self):
        bad = json.loads(json.dumps(self.draft))
        next(s for s in bad['states'] if s['id'] == 'policy.issued')['sla_min'] = None
        out, _ = self.e.run_skill('publisher', draft=bad, approval=None)
        self.assertFalse(out['ok'])
        self.assertTrue(any('approval' in x for x in out['errors']))
        self.assertTrue(any('SLA' in x for x in out['errors']))
        self.e.edit_draft('document.sent', {'sla_min': 15})
        self.assertFalse(self.e.approve()['ok'])
        for state in self.e.journey['draft']['states']:
            self.assertTrue(self.e.save_node(state['id'])['ok'])
            self.assertTrue(self.e.approve_node(state['id'], checks=dict(evidence=1, timing=1, recovery=1))['ok'])
        self.assertTrue(self.e.save_journey()['ok'])
        out = self.e.approve()
        self.assertTrue(out['ok'])
        self.assertIsNone(self.e.active_version())
        out = self.e.publish()
        self.assertTrue(out['ok'])
        self.assertEqual(out['version']['id'], 'v1')

    def test_3_analyst_evals(self):
        ev = evals('analyst')
        probs = {p['signature']: p for p in self.e.problems.values()}
        for case in ev.values():
            p = probs.get(case['signature'])
            self.assertIsNotNone(p, (case, list(probs)))
            if 'segment' in case:
                self.assertEqual(f"{p['segment']['dim']}={p['segment']['value']}", case['segment'])
            self.assertEqual(p['class'], case['class'])
            if 'root_cause_fn' in case:
                self.assertEqual(p['root_cause']['fn'], case['root_cause_fn'])
            if 'root_cause_error' in case:
                self.assertEqual(p['root_cause']['error'], case['root_cause_error'])

    def test_4_supervision_and_doer(self):
        self.e.fast_forward(12)
        asg = list(self.e.assignments.values())
        self.assertTrue(any(a['state'] == 'payment.captured' and a['executor'] == 'doer' and a['action'] == 'republish_issuance_request' for a in asg))
        self.assertTrue(any(a['state'] == 'policy.issuance_blocked' and a['executor'] == 'human' and a['team'] == 'Policy Operations' for a in asg))
        verified = [a for a in asg if a['status'] == 'verified']
        self.assertTrue(verified)
        self.assertTrue(all(a['proof']['source'] for a in verified))
        keys = [r['idempotency_key'] for a in asg for r in a.get('receipts', [])]
        self.assertEqual(len(keys), len(set(keys)), 'idempotency keys must be unique')

    def test_5_code_fix_evals_and_release_loop(self):
        ev = evals('code_fix')
        fixes = {self.e.problems[f['problem']]['state']: f for f in self.e.fixes.values()}
        upi, pdf = fixes['payment.captured'], fixes['policy.issued']
        self.assertIn(ev['upi-learn-from-412']['introducing_subject_contains'], upi['introducing']['subject'])
        self.assertIn(ev['pdf-learn-from-431']['introducing_subject_contains'], pdf['introducing']['subject'])
        self.assertTrue(upi['tests']['reproduced'] and upi['tests']['after']['ok'])
        self.assertIn('PDF_TIMEOUT_S = 12', pdf['diff'])
        with self.assertRaises(PermissionError):
            self.e.run_skill('release', fix=upi['id'], approval=None)
        self.e.launch_fix(upi['id'])
        self.e.launch_fix(pdf['id'])
        self.e.fast_forward(60)
        for f in (upi, pdf):
            p = self.e.problems[f['problem']]
            self.assertTrue(p.get('fix_verified'), p.get('post_deploy'))
            self.assertIn(p['status'], ('fix_deployed', 'resolved'))

    def test_6_humans_and_evidence_lag(self):
        open_h = [a for a in self.e.assignments.values() if a['executor'] == 'human' and a['status'] in ('open', 'escalated')]
        self.assertTrue(open_h)
        a = self.e.human_complete(open_h[0]['id'])
        self.assertEqual(a['status'], 'awaiting_proof')
        self.e.fast_forward(30)
        self.assertEqual(self.e.assignments[a['id']]['status'], 'verified')
        self.assertTrue(all(r['state'] not in ('document.sent',) or not r['overdue'] or r['entered'] + 10 + 12 < self.e.now
                            for r in self.e.runs.values()))

    def test_7_persistence(self):
        self.e.save()
        again = Engine(self.dir / 'state')
        self.assertEqual(len(again.runs), len(self.e.runs))
        self.assertEqual(again.runtime.sha, self.e.runtime.sha)


if __name__ == '__main__':
    unittest.main()
