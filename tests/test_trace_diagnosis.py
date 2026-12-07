import base64
import json
import unittest

from agents.trace_conversation.diagnosis import diagnose
from core.contracts import IssueScope
from integrations.github_trace import GitHubTrace


class TraceDiagnosisTests(unittest.TestCase):
    def setUp(self):
        self.scope = IssueScope('invitation', 'Workspace', 'Onboarding', 'Invitation delivery missing',
                                '2026-11-23', '2026-11-29', 'source', 'taxonomy')
        self.sources = [{'label': 'workspace/invitations.py', 'source': 'pinned reference',
                         'code': '8: def deliver_invitation(invitation):\n9:     queue.publish(invitation)'}]
        self.warehouse = {'status': 'observed', 'matching_tickets': 0}

    def test_candidate_can_be_reported_without_sending_code(self):
        result = diagnose(self.scope, self.sources, self.warehouse)
        self.assertEqual(result['status'], 'Candidate located')
        self.assertIn('deliver_invitation', result['location'])
        self.assertNotIn('queue.publish', json.dumps(result))

    def test_model_analysis_uses_pinned_code_and_preserves_support_scope(self):
        def complete(_, prompt):
            evidence = json.loads(prompt)
            self.assertIn('queue.publish', evidence['code_excerpts']['C1'])
            self.assertEqual(evidence['warehouse_support']['matching_tickets'], 0)
            return json.dumps({'answer': 'Inspect the invitation queue publish handoff.',
                               'next_step': 'Verify whether a failed publish is retried.', 'evidence_ids': ['C1']})

        result = diagnose(self.scope, self.sources, self.warehouse, complete=complete)
        self.assertEqual(result['status'], 'Code hypothesis')
        self.assertEqual(result['evidence'][0]['id'], 'C1')

    def test_related_words_in_another_journey_are_not_a_journey_match(self):
        def request(path, _token):
            if path.startswith('/search/code?'):
                return {'items': [{'repository': {'full_name': 'ackotech/claims'}, 'path': 'invitation_delivery.py'}]}
            if '/commits?' in path:
                return [{'sha': 'a' * 40}]
            code = b'def deliver_invitation(): pass'
            return {'type': 'file', 'encoding': 'base64', 'size': len(code),
                    'content': base64.b64encode(code).decode()}

        reader = GitHubTrace(lambda _: None, lambda _: ({'ackotech/claims'}, False), request=request)
        self.assertEqual([], reader.inspect(self.scope, lambda _: None))

    def test_schema_or_constants_alone_do_not_locate_the_handoff(self):
        self.sources[0]['role'] = 'supporting'
        result = diagnose(self.scope, self.sources, self.warehouse)
        self.assertEqual('Needs source evidence', result['status'])
        self.assertEqual(1, len(result['evidence']))
