"""Ask OWE → Brief → Source Discovery (v2) → Journey Mapping, wired into the platform runtime.

No network: demo warehouse fixtures and a scripted stand-in for Bifrost (tests/fake_bifrost.py).
    python3 -m unittest tests.test_owe_discovery -v
"""
import json
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Hermetic suite: unittest imports every test module before running any test, and
# owe.discovery.config freezes the environment at import time. tests.demo_env pins the
# demo fixtures and the fake Bifrost gateway before the first owe import, whichever
# module unittest happens to import first (test_analyst_publication sorts before us).
from tests import demo_env  # noqa: E402,F401
from tests.demo_env import PORT, TMP  # noqa: E402

from owe.discovery import atlas, guards, llm  # noqa: E402
from owe.discovery.api import send_to_mapping  # noqa: E402
from owe.discovery.casebook import Casebook  # noqa: E402
from owe.discovery.config import Settings  # noqa: E402
from owe.discovery.connectors.bigquery import _decode_row  # noqa: E402
from owe.discovery.discovery import Runner  # noqa: E402
from owe.engine import Engine  # noqa: E402
from owe.skillkit import Context, Ledger, Toolkit, load_skills  # noqa: E402


def evals(name):
    return {c['id']: c for c in json.loads((ROOT / 'owe' / 'skills' / name / 'evals' / 'cases.json').read_text())}


def wait(case, timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if case.data.get('status') in {'ready', 'failed', 'stopped'}:
            return
        time.sleep(0.1)
    raise AssertionError(f'case did not finish: {case.data.get("status")}')


class Guards(unittest.TestCase):
    def test_pii_on_real_kyc_columns(self):
        for c in ['pan', 'meta_data_pan', 'phone', 'phone_hashed', 'dob', 'name', 'input_name', 'meta_data', 'pg_response_payer_vpa']:
            self.assertTrue(guards.is_pii(c), c)
        for c in ['status', 'kyc_purpose', 'updated_on', 'reference_id', 'table_name', 'event_name']:
            self.assertFalse(guards.is_pii(c), c)

    def test_identifiers_and_rest_rows(self):
        with self.assertRaises(guards.Denied):
            guards.table_ref('ds.t`; DROP TABLE x', 'p')
        fields = [{'name': 'latest', 'type': 'TIMESTAMP'}, {'name': 'n', 'type': 'INTEGER'}]
        self.assertEqual(_decode_row(fields, {'f': [{'v': '1796508298.378617'}, {'v': '7'}]}), {'latest': '2026-12-05 22:04:58', 'n': 7})


class BigQueryConnection(unittest.TestCase):
    def test_auto_mode_recovers_when_bigquery_credentials_become_available(self):
        settings = Settings()
        settings.mode_setting = 'auto'
        with patch('owe.discovery.config.time.monotonic', return_value=100) as clock, \
             patch('owe.discovery.config._bigquery_credentials_available', side_effect=[False, True]) as check:
            self.assertTrue(settings.demo)
            clock.return_value = 120
            self.assertTrue(settings.demo)
            self.assertEqual(check.call_count, 1)
            clock.return_value = 130
            self.assertFalse(settings.demo)
            self.assertEqual(check.call_count, 2)


class BriefSkill(unittest.TestCase):
    def test_evals_rule_path(self):
        skills, ledger = load_skills(), Ledger()
        for case in evals('brief').values():
            ctx = Context(skills['brief'], Toolkit(), ledger, 0, {'message': case['input']})
            card = skills['brief'].module.run(ctx)
            exp = case['expect']
            if 'lob' in exp:
                self.assertEqual(card['lob'], exp['lob'], case['id'])
            for st in exp.get('states_include', []):
                self.assertIn(st, [s['state'] for s in card['journey_states']], case['id'])
            for word in exp.get('questions_do_not_ask_for', []):
                self.assertFalse(any(word.lower() in q['question'].lower() for q in card['open_questions']), case['id'])
        self.assertEqual(ledger.items[-1]['skill'], 'brief')


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gw = subprocess.Popen([sys.executable, str(ROOT / 'tests' / 'fake_bifrost.py'), str(PORT)])
        time.sleep(0.8)
        cls.engine = Engine(TMP / 'studio', fresh=True)
        atlas.seed_from_pack(ROOT / 'owe' / 'context' / 'sources.json')

    @classmethod
    def tearDownClass(cls):
        cls.gw.terminate()
        cls.gw.wait(timeout=5)
        shutil.rmtree(TMP, ignore_errors=True)

    def run_case(self, text, engine=None, **kw):
        case = Casebook().create(text)
        Runner(case, engine=engine or self.engine, **kw).start('intake')
        wait(case)
        return case

    def test_0_atlas_seeded_from_knowledge_pack(self):
        e = atlas.load('table', 'payinservice_silver.payment_flat')
        self.assertIsNotNone(e)
        self.assertIn('payment.captured', [p['state'] for p in e['proves']])

    def test_1_brief_to_handoff_with_ledger_and_trace(self):
        ev = evals('source_discovery')
        case = self.run_case('Auto customers paid but are stuck at KYC since Tuesday')
        d = case.data
        self.assertEqual(d['status'], 'ready')
        self.assertEqual(d['skill'], {'name': 'source-discovery', 'version': '2.1.0'})
        self.assertEqual(d['handoff']['for_module'], ev['v2-handoff-to-mapping']['expect']['handoff.for_module'])
        kinds = [self.engine.ledger.get(i)['kind'] for i in d['decisions']]
        self.assertEqual(kinds, ['brief', 'sources'])
        tools = [e for e in case.events if e['type'] == 'tool']
        self.assertTrue(all(e.get('why') for e in tools), 'every step states why')
        patches = {e['target']: e['patch'] for e in case.events if e['type'] == 'patch'}
        pii = next(e for e in tools if e['name'] == 'warehouse_profile_column' and e['args'].get('column') == 'pan')
        self.assertEqual(patches[pii['seq']]['status'], 'denied')
        entry = atlas.load('table', 'central_kyc_prod_silver.kyc_request_flat')
        self.assertEqual(entry['status'], 'candidate')
        self.assertEqual(entry['facts']['status_values']['status'][0]['value'], 'SUCCESS')

    def test_2_second_case_reuses_atlas(self):
        case = self.run_case('Health buyers stuck at KYC')
        by = case.data['stats']['by_origin']
        self.assertGreaterEqual(by.get('atlas', 0) + by.get('cache', 0), 2)
        self.assertGreater(case.data['stats']['bytes_saved'], 0)

    def test_3_grants_enforced_and_ledgered(self):
        case = Casebook().create('Auto customers paid but are stuck at KYC')
        r = Runner(case, engine=self.engine)
        r.skill.tools = [t for t in r.skill.tools if t != 'warehouse.usage']
        r.start('intake').join(30)
        wait(case)
        patches = {e['target']: e['patch'] for e in case.events if e['type'] == 'patch'}
        usage = next(e for e in case.events if e['type'] == 'tool' and e['name'] == 'warehouse_table_usage')
        self.assertEqual(patches[usage['seq']]['status'], 'denied')
        self.assertTrue(any(d['kind'] == 'guardrail' and 'warehouse.usage' in d['title'] for d in self.engine.ledger.items))

    def test_4_handoff_runs_journey_mapping_agent(self):
        case = self.run_case('Car insurance paid by UPI but policy not issued')
        out = send_to_mapping(case, self.engine)
        draft = self.engine.journey['draft']
        self.assertEqual(draft['discovery']['case'], case.id)
        self.assertEqual(case.data['modules']['journey_mapping']['status'], 'done')
        self.assertEqual(self.engine.ledger.get(out['decision'])['skill'], 'journey-mapping')

    def test_5_model_selection_validated(self):
        self.assertEqual(llm.validate_selection('bifrost', 'anthropic/claude-sonnet-5-5')['model'], 'anthropic/claude-sonnet-5-5')
        with self.assertRaises(ValueError):
            llm.validate_selection('bifrost', 'made/up-model')
        with self.assertRaises(ValueError):
            llm.validate_selection('openai', 'anthropic/claude-sonnet-5-5')
        self.assertEqual(llm.default_model(), 'anthropic/claude-sonnet-5-5')
        self.assertTrue(llm.check_model('anthropic/claude-sonnet-5-5')['ok'])

    def test_6_rule_based_without_gateway(self):
        from owe.discovery import config
        old = config.settings.bifrost_url
        config.settings.bifrost_url = 'http://127.0.0.1:1'
        try:
            case = self.run_case('Payment done but policy not issued for car insurance', model='anthropic/claude-sonnet-5-5')
            self.assertEqual(case.data['mode'], 'rules')
            self.assertIsNotNone(case.data['handoff'])
        finally:
            config.settings.bifrost_url = old

    def test_7_casebook_replays_after_restart(self):
        book = Casebook()
        self.assertGreaterEqual(len(book.list()), 4)
        self.assertTrue(book.get(book.list()[0]['id']).events)


if __name__ == '__main__':
    unittest.main(verbosity=2)
