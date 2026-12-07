"""Voice of Customer insights: top 10% problems, statements, daily persistence."""
import os
import tempfile
import unittest
from pathlib import Path


class VocTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        from owe.discovery import voc
        self.voc = voc
        self._dir = voc.DATA_DIR
        voc.DATA_DIR = Path(self.tmp.name)
        voc._cache.clear()

    def tearDown(self):
        self.voc.DATA_DIR = self._dir
        self.voc._cache.clear()
        self.tmp.cleanup()

    def test_snapshot_top_ten_percent_with_statements(self):
        out = self.voc._snapshot(14)
        t = out['totals']
        self.assertEqual(t['top'], -(-t['problems'] // 10))
        p = out['problems'][0]
        for k in ('lob_group', 'journey', 'type', 'reason', 'tickets', 'statement', 'share_pct'):
            self.assertIn(k, p)
        self.assertIn('Journey to construct', p['statement'])
        self.assertFalse(any('ivr' in x['reason'].lower() or 'undefined' in x['reason'].lower() for x in out['problems']))
        self.assertTrue(out['trend']['dates'])

    def test_boards_are_stored_per_day_and_readable(self):
        os.environ['OWE_DISCOVERY_MODE'] = 'demo'
        b = self.voc.insights(days=7)
        self.assertTrue(b['history'])
        again = self.voc.insights(days=7, day=b['meta']['day'])
        self.assertTrue(again['stored'])
        self.assertEqual(len(again['problems']), len(b['problems']))

    def test_voc_seed_sets_brief_facts(self):
        from owe.discovery import intake
        card, _ = intake.capture_rules([{'role': 'user', 'text': 'communication gap policy document'}])
        card = intake.apply_voc(card, dict(lob='Embedded', journey='Claim', type='Claim Status', reason='Claim under Verification',
                                           tickets=1964, rank=3, day='2026-12-07'), 'rules')
        self.assertEqual(card['lob'], 'embedded')
        states = [s['state'] for s in card['journey_states']]
        self.assertEqual((states[0], states[-1]), ('claim.registered', 'claim.settled'))
        self.assertIn('claim.under_review', states)


if __name__ == '__main__':
    unittest.main()
