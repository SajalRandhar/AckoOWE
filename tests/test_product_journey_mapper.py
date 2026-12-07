from pathlib import Path
from unittest import TestCase

from agents.journey_mapping.github_source import PinnedJourneySources, inspect_python
from agents.journey_mapping.mapper import map_journey
from agents.journey_mapping.product_mapper import build_review
from core.contracts import IssueScope


class ProductJourneyMapperTests(TestCase):
    def test_pinned_source_produces_inactive_journey_review_without_a_model(self):
        scope = IssueScope('test', 'Motor', 'Purchase', 'checkout policy', '', '', 'test', 'test',
                           api_hint='/motor/policy/checkout')
        fixture = Path(__file__).resolve().parents[1] / 'domains/payments/discovery_repo/checkout.py'
        paths = inspect_python(fixture.read_text(), 'checkout.py', scope)
        source = {'repository': 'demo', 'path': 'checkout.py', 'commit': 'a' * 40, 'static_paths': paths}
        result = map_journey(scope, PinnedJourneySources([source]))
        self.assertEqual('code_only', result['status'])
        self.assertEqual(0, result['sample_cases'])
        review = build_review(scope, result, {'problem': scope.reason, 'warehouse': {'status': 'unavailable'}})
        self.assertFalse(review['activate'])
        self.assertIsNone(review['approval'])
        self.assertTrue(review['branches'])
        self.assertEqual(64, len(review['skill_digest']))
        self.assertTrue(all(stage['observed_cases'] is None for stage in review['stages']))
        self.assertTrue(all('/blob/' + 'a' * 40 in stage['source'] for stage in review['stages']))

    def test_ambiguous_code_paths_remain_unresolved(self):
        scope = IssueScope('test', 'Motor', 'Purchase', 'checkout policy', '', '', 'test', 'test')
        fixture = Path(__file__).resolve().parents[1] / 'domains/payments/discovery_repo/checkout.py'
        paths = inspect_python(fixture.read_text(), 'checkout.py', scope)
        self.assertTrue(paths)
        source = {'repository': 'demo', 'path': 'checkout.py', 'commit': 'a' * 40, 'static_paths': paths}
        mapping = map_journey(scope, PinnedJourneySources([source, {**source, 'repository': 'another-demo'}]))
        self.assertEqual('needs_sources', mapping['status'])
