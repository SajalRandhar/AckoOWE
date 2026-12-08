import unittest
from unittest import mock

from tests import demo_env  # Set hermetic settings before importing OWE.

from domains.auto import vahan_attempts as va
from owe.skills.journey_mapping import agent as mapper
from owe.skillkit import Context, Ledger, ToolDenied, Toolkit, load_skills


class VahanAttemptsSqlTest(unittest.TestCase):
    def test_rules_are_in_the_query(self):
        sql = va.render_sql('attempts')
        self.assertIn("vehicle_type IN ('car', 'bike')", sql)
        self.assertIn('issue_date IS NOT NULL', sql)
        self.assertIn('PARTITION BY TRIM(policy_number), id', sql)            # one row per policy + attempt
        self.assertIn('MIN(created_on) OVER', sql)                            # earliest created_on
        self.assertIn('ORDER BY last_updated_on DESC', sql)                   # status from the latest update
        self.assertIn("LEFT JOIN attempts AS a", sql)
        on = sql.split('LEFT JOIN attempts AS a', 1)[1].split('\n)\n', 1)[0]
        self.assertIn("DATE(a.attempt_created_on, 'Asia/Kolkata') >= i.issue_date", on)   # filter lives in the join
        self.assertNotIn("status IN", sql)                                     # all statuses kept

    def test_policy_mode_labels_missing_and_flags_scheduled(self):
        sql = va.render_sql('policy')
        self.assertIn(va.NO_RECORD, sql)
        self.assertIn('COALESCE(last_updated_on, attempt_created_on) DESC', sql)
        self.assertIn("status = 'SCHEDULED' AS scheduled_without_upload_evidence", sql)

    def test_summary_returns_no_policy_numbers(self):
        sql = va.render_sql('summary')
        final = sql.split('FROM per_policy')[0].rsplit('SELECT', 1)[1]
        self.assertNotIn('policy_number', final)
        self.assertIn('GROUP BY status', sql)

    def test_bounds_and_inputs_are_validated(self):
        self.assertIn("issue_date >= DATE '2026-12-01'", va.render_sql('policy', issued_from='2026-12-01'))
        for bad in (dict(issued_from="2026-12-01' OR 1=1"), dict(issuance_table='a;b'), dict(upload_status_table='x.y')):
            with self.assertRaises(ValueError):
                va.render_sql('policy', **bad)
        with self.assertRaises(ValueError):
            va.render_sql('drop')

    def test_results_are_attributed_to_gbq_and_mask_policy_numbers(self):
        sql = va.render_sql('attempts')
        out = va.result('attempts', [dict(policy_number='SYNTHETIC2026/00', status='SCHEDULED')], sql, job_id='job-1')
        self.assertEqual(out['source']['source_type'], 'gbq')
        self.assertEqual(out['source']['job_id'], 'job-1')
        self.assertEqual({t['ref'] for t in out['source']['tables']}, {va.ISSUANCE_TABLE, va.UPLOAD_STATUS_TABLE})
        self.assertNotIn('SYNTHETIC2026', repr(out))
        self.assertIn('policy_ref', out['rows'][0])
        self.assertTrue(all(r['kind'] == 'table' and 'gbq' in r['tags'] for r in va.source_records()))


class JourneyMapperGrantTest(unittest.TestCase):
    def run_mapper(self, tool):
        skill = load_skills()['journey-mapping']
        kit = Toolkit()
        kit.register('warehouse.vahan_attempts', tool)
        ctx = Context(skill, kit, Ledger(), 0.0, dict(intent='x', vahan_attempts=dict(mode='summary')))
        with mock.patch.object(mapper, '_run', return_value=dict(states=[], source_gaps=[])):
            return mapper.run(ctx), ctx

    def test_attempt_evidence_is_attached_on_request(self):
        sql = va.render_sql('summary')
        tool = lambda **kw: va.result(kw['mode'], [dict(status='SCHEDULED', policies=3)], sql, job_id='job-9')
        draft, ctx = self.run_mapper(tool)
        self.assertEqual(draft['attempt_evidence']['source']['source_type'], 'gbq')
        self.assertEqual(ctx.decisions[-1]['outcome'], 'evidence')

    def test_unavailable_bigquery_is_a_gap_not_invented_rows(self):
        def down(**kw):
            raise ValueError('Vahan attempts BigQuery evidence is unavailable: no access')
        draft, ctx = self.run_mapper(down)
        self.assertNotIn('attempt_evidence', draft)
        self.assertIn('unavailable', draft['source_gaps'][0])
        self.assertEqual(ctx.decisions[-1]['outcome'], 'needs_sources')

    def test_skill_grants_the_tool(self):
        self.assertIn('warehouse.vahan_attempts', load_skills()['journey-mapping'].tools)

    def test_ungranted_skill_is_denied(self):
        skill = load_skills()['analyst']
        ctx = Context(skill, Toolkit(), Ledger(), 0.0, {})
        with self.assertRaises(ToolDenied):
            ctx.tool('warehouse.vahan_attempts')


if __name__ == '__main__':
    unittest.main()
