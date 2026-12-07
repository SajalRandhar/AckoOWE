import tempfile
import unittest
from pathlib import Path

from core.discovery_intake import scope_intent
from integrations.git_discovery import GitSnapshot, demo_repository, git
from integrations.journey_sources import JourneySources
from integrations.trace_code import inspect_checkout


class CommittedSourceTests(unittest.TestCase):
    def test_trace_reads_relevant_typescript_from_pinned_git(self):
        with tempfile.TemporaryDirectory() as directory:
            checkout = Path(directory).resolve()
            git(checkout, 'init', '-q')
            path = checkout / 'PolicyDocumentDelivery.ts'
            path.write_text('export function deliverPolicyDocument() { return null; }\n')
            git(checkout, 'add', '--', path.name)
            git(checkout, '-c', 'user.name=OWE Test', '-c', 'user.email=owe@example.invalid',
                '-c', 'commit.gpgsign=false', 'commit', '-qm', 'Add delivery service')
            path.write_text('UNCOMMITTED WORKTREE')
            excerpts, receipt = inspect_checkout(checkout, 'Why does policy document delivery fail?')
            self.assertEqual(path.name, excerpts[0]['label'])
            self.assertIn(GitSnapshot.open(checkout).commit, excerpts[0]['source'])
            self.assertIn('return null', excerpts[0]['code'])
            self.assertNotIn('UNCOMMITTED', excerpts[0]['code'])
            self.assertIn('Git commit', receipt)

    def test_discovery_reacts_to_committed_source_and_retains_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = Path(__file__).parents[1] / 'domains' / 'payments' / 'discovery_repo'
            checkout = demo_repository(source, root)
            reader = JourneySources(root, checkout)
            scope = scope_intent('Track motor policy after checkout', 'synthetic-support-2', 'demo-reasons-2')
            progress = []
            read = lambda: reader.read(scope, lambda label, status: progress.append(label))
            before = read()
            self.assertEqual(('document.accessible', 'payment.failed'), before.outcome_ids)
            self.assertIn('checkout.py:', before.stages[0].source_ref)
            self.assertTrue(any(ref['label'] == 'motor_policy' for ref in before.dependencies))
            file = checkout / 'checkout.py'
            file.write_text(file.read_text() + "    emit('receipt.sent', proposal)\n")
            self.assertEqual(before, read())
            git(checkout, 'add', '--', 'checkout.py')
            git(checkout, '-c', 'user.name=OWE Test', '-c', 'user.email=owe@example.invalid', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'Add receipt event')
            after = read()
            self.assertNotEqual(before.git_revision, after.git_revision)
            self.assertIn(('document.accessible', 'receipt.sent'), after.transitions)
            self.assertIn('receipt.sent', after.outcome_ids)
            self.assertTrue(any('Reading checkout.py' in line for line in progress))
