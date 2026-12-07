import os
import subprocess
import unittest
from unittest.mock import patch

from integrations.github_cli import GitHubCLI
from integrations.github_trace import GitHubSourceError


class GitHubCLITests(unittest.TestCase):
    def test_checks_configured_account_and_uses_keyring_with_get(self):
        cli = GitHubCLI('/path/to/gh', 'configured-user')
        result = subprocess.CompletedProcess([], 0, b'{"login":"configured-user"}', b'')
        with patch.dict(os.environ, {'GH_TOKEN': 'ignored'}), patch(
            'integrations.github_cli.subprocess.run', return_value=result
        ) as run:
            cli.session('operator')
        self.assertEqual(run.call_args.args[0], [
            '/path/to/gh', 'api', '--hostname', 'github.com', '--method', 'GET', '--', '/user',
        ])
        self.assertNotIn('GH_TOKEN', run.call_args.kwargs['env'])

    def test_rejects_different_active_account(self):
        cli = GitHubCLI('/path/to/gh', 'configured-user')
        with patch.object(cli, 'request', return_value={'login': 'other-user'}):
            with self.assertRaisesRegex(GitHubSourceError, 'does not match'):
                cli.session('operator')
