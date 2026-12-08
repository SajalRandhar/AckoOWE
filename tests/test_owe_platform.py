"""OWE platform tests, including every skill's evals/cases.json.

    python3 -m unittest discover -s tests -t . -v
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree

from tests import demo_env  # noqa: E402,F401  # hermetic env; precedes every owe import

from owe.engine import Engine
from owe.render_skill_diagrams import OUTPUT, load_workflows, source_digest
from owe.server import HLD, Views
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

    def test_skill_pages_expose_current_workflow_images(self):
        skills = load_skills()
        workflows = load_workflows()
        self.assertEqual(set(workflows), set(skills))
        self.assertEqual({box['skill'] for box in HLD if box['skill']}, set(skills))
        views = Views(SimpleNamespace(skills=skills))
        for name, source in workflows.items():
            with self.subTest(skill=name):
                detail = views.skill_detail(name)
                self.assertEqual(detail['workflow_diagram'], f'/skill-diagrams/{name}.svg')
                image = OUTPUT / f'{name}.svg'
                self.assertIn(source_digest(source), image.read_text().splitlines()[0])
                svg = ElementTree.parse(image).getroot()
                self.assertEqual(svg.tag, '{http://www.w3.org/2000/svg}svg')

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
        # GitHub-first: the binding comes from code at a pinned commit, not from the catalog.
        from owe.skills.source_discovery.agent import mine_state_tables
        from owe import fixture_repo
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            repo = fixture_repo.build(Path(tmp) / 'svc')
            sha = fixture_repo.git(repo, 'rev-parse', 'HEAD').strip()
            mined = mine_state_tables(lambda *a: fixture_repo.git(repo, *a), sha)
            exp = ev['binds-document-sent']
            self.assertIn(exp['state'], mined)
            self.assertIn(exp['code_mined'], mined[exp['state']][0]['file'])
            self.assertEqual(mined[exp['state']][0]['table'], exp['table'])
            # a state the code does not link is a gap, never a catalog guess
            self.assertNotIn(ev['github-first-no-catalog-guessing']['unlinked_state'], mined)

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


class NodeProperties(unittest.TestCase):
    """Per-node property defaults, cURL composition, edit rules, digests and the re-check cadence."""

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        cls.e = Engine(cls.dir / 'state', fresh=True)
        cls.draft = cls.e.discover()
        cls.ids = {s['id']: s for s in cls.draft['states']}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def approve_all(self, e, draft):
        for st in draft['states']:
            self.assertTrue(e.save_node(st['id'])['ok'])
            self.assertTrue(e.approve_node(st['id'], checks=dict(evidence=1, timing=1, recovery=1))['ok'])

    def test_1_property_defaults_and_escalation_rule(self):
        ev, ids = evals('journey_mapping'), self.ids
        exp = ev['escalation-rule-v1']
        self.assertEqual({k for k, s in ids.items() if s['escalation_node']}, set(exp['escalation_nodes']))
        self.assertEqual({k for k, s in ids.items() if not s['escalation_node']}, set(exp['non_escalation_nodes']))
        self.assertTrue(all(s['escalation_reason'] for s in ids.values()), 'every node carries an escalation reason')
        self.assertTrue(all(s['sla_percentile'] == 'p50' for s in ids.values()))
        self.assertTrue(all(set(s['sla_percentiles']) >= {'p50', 'p60', 'p90', 'p95', 'n'} for s in ids.values()))
        for s in ids.values():
            if s['escalation_node']:
                self.assertEqual(s['next_best_sla'], s['sla_min'], s['id'])
            else:
                self.assertIsNone(s['next_best_sla'], s['id'])
        self.assertTrue(all(s['recovery_automation'] == 'human' for s in ids.values()),
                        'policy v1: every fixture recovery is a write or none — human by default')
        self.assertTrue(all(s['recovery_automation_basis'] for s in ids.values()))
        self.assertTrue(all(s['node_id'] == s['id'] and s['journey_id'] for s in ids.values()))
        self.assertTrue(all('escalation' in s['evidence_tiers'] and 'recovery_curl' in s['evidence_tiers']
                            for s in ids.values()))
        self.assertTrue(all(s['retry_safety']['safe_to_repeat'] == (s['guardrail'].get('floor') == 'autonomous')
                            for s in ids.values()))

    def test_2_per_edge_percentiles(self):
        ev, d = evals('journey_mapping'), self.draft
        self.assertGreater(len(d['edges']), 0)
        for e in d['edges']:
            self.assertTrue(set(e['stats']) >= {'p50', 'p60', 'p90', 'p95', 'n'})
        edge = next(e for e in d['edges'] if e['id'] == ev['per-edge-percentiles']['edge'])
        self.assertEqual(edge['stats']['n'], edge['observed'], 'edge n must equal the observed hop count')
        self.assertGreater(edge['stats']['n'], 0)

    def test_3_curls_from_the_host_registry(self):
        ev, ids = evals('journey_mapping')['curls-from-registry'], self.ids
        sha7 = self.draft['sha'][:7]
        for s in ids.values():
            vc = s['verification_curl']
            self.assertEqual(vc['method'], 'GET', s['id'])
            self.assertEqual(vc['path'], '/motor/orders/{order_id}/status', s['id'])
            self.assertEqual(vc['host'], ev['verification_host'], s['id'])
            self.assertEqual(vc['tier'], ev['fixture_tier'], s['id'])  # fixture hosts never claim code-verified
            self.assertIn('${OWE_TOKEN:', vc['value'])
            self.assertIn('--retry 0', vc['value'])
            self.assertFalse(vc['runtime_verified'])
            self.assertTrue(vc['route_evidence'].endswith(f'@{sha7}'), vc['route_evidence'])
            self.assertIn('status_api.py', vc['route_evidence'])
            self.assertTrue(vc['host_alternates'], 'other environments are recorded as alternates')
        rc = ids['payment.captured']['recovery_curl']
        self.assertEqual(rc['host'], ev['recovery_host'])
        self.assertEqual(rc['method'], 'POST')
        self.assertIn(ev['recovery_topic'], rc['value'])
        self.assertEqual(rc['tier'], 'candidate')  # ops-console route + fixture host
        self.assertIn('topic', rc['value'])
        # the dangerous GET (a read that re-fires the provider webhook) is filtered out
        self.assertTrue(ev['dangerous_gets_filtered'])
        self.assertNotIn('recheck', {s['verification_curl']['path'] for s in ids.values()})

    def test_4_host_registry_fixture_scan(self):
        reg = self.e.hosts.view()
        self.assertTrue(reg['origin'].startswith('fixture:'), reg['origin'])
        svc = reg['services']['motor-checkout-service']
        self.assertEqual(svc['prod']['host'], 'api.motor.acko.tech')
        self.assertEqual(svc['prod']['branch'], 'master')  # prod host from the prod branch
        self.assertIn('staging', svc)  # other environments recorded as alternates
        self.assertEqual(reg['services']['acko-ops-console']['prod']['host'], 'ops-console.internal.acko.tech')
        for envs in reg['services'].values():
            for entry in envs.values():
                self.assertEqual(entry['tier'], 'fixture')

    def test_5_edit_rules_and_rubric_enforcement(self):
        e, ids = self.e, self.ids
        cap = dict(ids['payment.captured'])
        # percentile switch recomputes the target from the observed sample
        e.edit_draft('payment.captured', {'sla_percentile': 'p90'})
        st = e.journey['draft']['states'][[s['id'] for s in e.journey['draft']['states']].index('payment.captured')]
        self.assertEqual(st['sla_min'], cap['sla_percentiles']['p90'])
        self.assertIn('p90', st['sla_basis'])
        self.assertIsNotNone(st['sla_value'])
        self.assertEqual(st['breach_threshold_min'], cap['sla_percentiles']['p90'])
        # custom keeps the edited target
        e.edit_draft('payment.captured', {'sla_percentile': 'custom'})
        self.assertEqual(st['sla_min'], cap['sla_percentiles']['p90'])
        with self.assertRaises(ValueError):
            e.edit_draft('payment.captured', {'sla_percentile': 'p99'})
        with self.assertRaises(ValueError):
            e.edit_draft('document.delivered', {'sla_percentile': 'p90'})  # terminal: nothing observed
        # escalation toggle: off clears next-best SLA, back on restores it
        e.edit_draft('document.bounced', {'escalation_node': False})
        st = e.journey['draft']['states'][[s['id'] for s in e.journey['draft']['states']].index('document.bounced')]
        self.assertFalse(st['escalation_node'])
        self.assertIsNone(st['next_best_sla'])
        self.assertIn('override', st['escalation_reason'])
        e.edit_draft('document.bounced', {'escalation_node': True})
        self.assertEqual(st['next_best_sla'], st['sla_min'])
        # next-best SLA is escalation-only and positive
        with self.assertRaises(ValueError):
            e.edit_draft('document.sent', {'next_best_sla': 10})
        e.edit_draft('document.sent', {'escalation_node': True})
        with self.assertRaises(ValueError):
            e.edit_draft('document.sent', {'next_best_sla': -1})
        # recovery automation: policy v2 — the rubric floor is a recommendation; flipping to the
        # agent is a recorded Journey Manager override, but the agent still needs an action to run
        with self.assertRaises(PermissionError):
            e.edit_draft('payment.failed', {'recovery_automation': 'ai_agent'})  # no composed recovery action
        e.edit_draft('policy.issued', {'recovery_automation': 'ai_agent'})  # restricted floor + action: allowed, recorded
        st = e.journey['draft']['states'][[s['id'] for s in e.journey['draft']['states']].index('policy.issued')]
        self.assertEqual(st['recovery_automation'], 'ai_agent')
        self.assertIn('Journey Manager override', st['recovery_automation_basis'])
        self.assertIn('recommends', st['recovery_automation_basis'])
        e.edit_draft('policy.issued', {'recovery_automation': 'human'})
        with self.assertRaises(PermissionError):
            e.edit_draft('document.sent', {'recovery_automation': 'ai_agent'})  # no composed recovery action
        e.edit_draft('payment.captured', {'recovery_automation': 'ai_agent'})  # autonomous floor: no override needed
        st = e.journey['draft']['states'][[s['id'] for s in e.journey['draft']['states']].index('payment.captured')]
        self.assertEqual(st['recovery_automation'], 'ai_agent')
        self.assertIn('override', st['recovery_automation_basis'])
        e.edit_draft('payment.captured', {'recovery_automation': 'human'})
        # an autonomous-floor node with no composed recovery action still refuses the agent
        st['recovery_curl'] = dict(value=None, tier='gap', method=None, path=None, host=None)
        with self.assertRaises(PermissionError):
            e.edit_draft('payment.captured', {'recovery_automation': 'ai_agent'})

    def test_6_approvals_bind_the_new_fields(self):
        from owe.journey_approval import node_digest
        e = self.e
        st = next(s for s in e.journey['draft']['states'] if s['id'] == 'payment.captured')
        before = node_digest(st, e.journey['draft']['sha'])
        e.edit_draft('payment.captured', {'next_best_sla': st['sla_min'] + 1})
        after = node_digest(st, e.journey['draft']['sha'])
        self.assertNotEqual(before, after, 'the approval digest must bind next_best_sla')
        self.assertIsNone(st['approval'], 'an edit resets the node approval')
        self.assertIsNone(e.journey['draft']['journey_approval'])

    def test_7_analyst_recheck_cadence(self):
        e = self.e
        self.approve_all(e, e.journey['draft'])
        self.assertTrue(e.save_journey()['ok'])
        self.assertTrue(e.approve()['ok'])
        self.assertTrue(e.publish()['ok'])
        v = e.active_version()
        idx = v['index']
        # the published index carries the cadence fields
        self.assertTrue(idx['payment.captured']['escalation_node'])
        self.assertIsNotNone(idx['payment.captured']['next_best_sla'])
        # _recheck_due: escalation runs are due on their own cadence, others never on their own
        due = e._recheck_due(dict(state='payment.captured', entered=0.0), v)
        self.assertTrue(due)
        self.assertFalse(e._recheck_due(dict(state='policy.issued', entered=0.0), v))
        # partial sweep: only the due escalation run advances, the global clock does not
        e.fast_forward(12)
        att = e.attention_runs()
        self.assertTrue(att)
        esc = next(r for r in att if idx[r['state']]['escalation_node'])
        other = next(r for r in att if not idx[r['state']]['escalation_node'])
        esc_before, other_before = esc.get('rechecks', 0), other.get('rechecks', 0)
        e._last_analyst = e.now  # global cadence not due
        esc['last_recheck'] = e.now  # not due yet either
        e.analyse()
        self.assertEqual(esc.get('rechecks', 0), esc_before, 'not due: no re-check')
        interval = idx[esc['state']]['next_best_sla'] or idx[esc['state']]['sla_min'] or 1
        esc['last_recheck'] = e.now - float(interval) - 0.01  # now due
        e.analyse()
        self.assertEqual(esc.get('rechecks', 0), esc_before + 1, 'due: re-checked on its own cadence')
        self.assertEqual(other.get('rechecks', 0), other_before, 'non-escalation runs ride the global cadence')
        self.assertEqual(e._last_analyst, e.now, 'a partial sweep does not advance the global clock')
        # a global sweep re-checks everything
        e._last_analyst = e.now - float(e.settings['analyst_every']) - 1
        e.analyse()
        self.assertGreaterEqual(other.get('rechecks', 0), other_before + 1)

    def test_8_migration_backfills_old_drafts(self):
        e = self.e
        # the draft is published after test_7: editing clones it back into a working draft
        e.edit_draft('document.delivered', {'label': 'Policy delivered'})
        draft = e.journey['draft']
        # simulate a draft saved before node properties existed
        old = next(s for s in draft['states'] if s['id'] == 'document.delivered')
        stale = next(s for s in draft['states'] if s['id'] == 'document.sent')
        for st in (old, stale):
            for k in ('node_id', 'sla_percentile', 'sla_percentiles', 'escalation_node', 'escalation_reason',
                      'next_best_sla', 'recovery_automation', 'recovery_automation_basis',
                      'recovery_automation_default', 'retry_safety', 'verification_curl', 'recovery_curl',
                      'evidence_tiers'):
                st.pop(k, None)
        self.assertTrue(e.save_node('document.delivered')['ok'])
        self.assertTrue(e.approve_node('document.delivered', checks=dict(evidence=1, timing=1, recovery=1))['ok'])
        e.save()
        again = Engine(self.dir / 'state')
        d2 = again.journey['draft']
        back = next(s for s in d2['states'] if s['id'] == 'document.delivered')
        self.assertEqual(back['sla_percentile'], 'p50')
        self.assertTrue(back['escalation_node'], 'promise-met terminals stay escalation nodes')
        self.assertEqual(back['recovery_automation'], 'human')
        self.assertIsNone(back['approval'], 'a backfilled node is a changed configuration: approval resets')
        self.assertEqual(back['draft_status'], 'unsaved')
        self.assertIsNone(d2['journey_approval'])
        # published drafts are never migrated in place
        self.assertIn('recovery_automation', next(s for s in again.journey['versions'][-1]['states']
                                                  if s['id'] == 'document.delivered'))


if __name__ == '__main__':
    unittest.main()
