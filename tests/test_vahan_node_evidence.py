import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from tests import demo_env  # Set hermetic settings before importing OWE.

from analyst_agent.monitor.probes import observation
from domains.auto.vahan import CONFIRMED_NODE, assess_node, verification_curl
from domains.auto.vahan_mapping import MAPPING_SQL, draft_from_observations, render_warehouse_sql
from owe.skills.journey_mapping.validity import assess
from owe.storage.artifact_store import ArtifactStore


class VahanNodeEvidenceTest(unittest.TestCase):
    now = datetime(2026, 12, 8, 12, tzinfo=timezone.utc)
    case = dict(case_ref='a' * 64, policy_number='SYNTHETIC2026/00',
                started_at='2026-12-08T11:55:00Z')

    def assess(self, node, status, *, number=None, observed_at='2026-12-08T11:59:50Z', confirmed_at=None):
        record = dict(policy_number=number or self.case['policy_number'], status=status,
                      request_body='private source data outside the handoff')
        capture = dict(observed_at=observed_at, confirmed_at=confirmed_at, response={'iib_status': record})
        return assess_node(node, self.case, capture, now=self.now, max_age_s=30)

    def test_uploaded_confirmation_follows_analyst_contract(self):
        result = self.assess(CONFIRMED_NODE, 'UPLOADED', confirmed_at='2026-12-08T11:59:00Z')
        normalized = observation(result['observation'], CONFIRMED_NODE,
                                 self.case['case_ref'], datetime.fromisoformat(self.case['started_at'].replace('Z', '+00:00')),
                                 self.now, 30)
        self.assertEqual(normalized['state'], 'reached')
        self.assertNotIn(self.case['policy_number'], json.dumps(result))
        self.assertNotIn('private source data', json.dumps(result))

    def test_success_waits_for_confirmation(self):
        result = self.assess(CONFIRMED_NODE, 'SUCCESS')
        self.assertEqual(result['observation']['state'], 'pending')
        self.assertIsNone(result['rectification'])

    def test_uploaded_without_occurrence_time_has_an_evidence_gap(self):
        result = self.assess(CONFIRMED_NODE, 'UPLOADED')
        self.assertIn('confirmation time', result['evidence_gap'])
        self.assertIsNone(result['observation'])

    def test_upload_failure_proposes_review_and_recheck(self):
        result = self.assess('vahan.upload_submitted', 'FAILURE')
        self.assertEqual(result['rectification']['decision'], 'supervisor_review')
        self.assertEqual(result['rectification']['max_attempts'], 1)
        self.assertEqual(result['rectification']['recheck_node'], CONFIRMED_NODE)
        self.assertIsNone(result['observation'])
        unrelated = self.assess('customer.status_visible', 'FAILURE')
        self.assertIsNone(unrelated['rectification'])

    def test_sibling_or_stale_failure_has_no_rectification(self):
        for result in (self.assess('vahan.upload_prepared', 'FAILURE', number='SYNTHETIC2026/01'),
                       self.assess('vahan.upload_prepared', 'FAILURE', observed_at='2026-12-08T11:58:00Z')):
            self.assertTrue(result['evidence_gap'])
            self.assertIsNone(result['rectification'])


class VahanWarehouseMappingTest(unittest.TestCase):
    table = 'test-project.test_dataset.upload_status'
    host = 'auto-policy.example.test'

    def test_map_uses_observed_paths_and_exact_version_proof(self):
        common = dict(observations=3, cases=3, timed=0, latest_at='2026-12-08T12:00:00Z',
                      observed_at='2026-12-08T13:00:00Z')
        rows = [dict(common, from_status=old, to_status=new, node_rollup=new is None)
                for old, new in [('ENTRY', None), ('ENTRY', 'FAILURE'), ('FAILURE', 'UPLOADED'),
                                 ('STARTED', 'SCHEDULED'), ('UPLOADED', 'SUCCESS')]]
        config = dict(job_id='test-job', billing_project='test-project', table=self.table, status_host=self.host,
                      intent='Vahan')
        draft = draft_from_observations(rows, **config)
        self.assertEqual([n['id'] for n in draft['states']],
                         ['vahan.upload_status_recorded', 'vahan.upload_failed', CONFIRMED_NODE])
        self.assertEqual(len(draft['edges']), 2)
        self.assertFalse(draft['publishable'])
        for node in draft['states']:
            self.assertEqual(node['source']['table'], self.table)
            curl = node['verification_curl']
            self.assertEqual(curl['host'], self.host)
            self.assertEqual(curl['method'], 'GET')
            self.assertIn('POLICY_NUMBER', curl['value'])
            self.assertNotIn(self.table, curl['value'])
            self.assertTrue(assess(node)['valid'])
        with self.assertRaisesRegex(ValueError, 'reachable UPLOADED'):
            draft_from_observations(rows[:2], **config)

    def test_production_connection_values_are_validated(self):
        self.assertIn(f'`{self.table}`', render_warehouse_sql(MAPPING_SQL, self.table))
        with self.assertRaisesRegex(ValueError, 'OWE_VAHAN_UPLOAD_TABLE'):
            render_warehouse_sql(MAPPING_SQL, 'test-project.dataset.table` JOIN other')
        with self.assertRaisesRegex(ValueError, 'OWE_VAHAN_STATUS_HOST'):
            verification_curl('UPLOADED', 'example.test/a')

    def test_replace_hides_previous_version_but_keeps_the_audit_record(self):
        with TemporaryDirectory() as temp:
            store = ArtifactStore(Path(temp) / 'artifacts.sqlite3')
            args = dict(kind='journey', identity='vahan', name='RTO: Vahan Upload', at=1.0)
            old = store.create_version(**args, status='approved', digest='old', payload={'states': []})
            new = store.create_version(**args, status='saved_draft', digest='new', payload={'states': []}, replace=old['id'])
            self.assertEqual(store.get(old['id'])['status'], 'archived')
            self.assertEqual([r['id'] for r in store.list('journey')], [new['id']])
            self.assertEqual(new['snapshot']['journeybook_id'], new['id'])
            self.assertEqual(new['version'], 2)
            with self.assertRaises(ValueError):
                store.create_version(**args, status='saved_draft', digest='again', payload={}, replace=old['id'])
            self.assertEqual([r['id'] for r in store.list('journey')], [new['id']])
