"""Use the local operator's GitHub CLI session for ACKO source reads."""

import json
import os
import re
import subprocess

from integrations.github_trace import GitHubSourceError, ORG


class GitHubCLI:
    def __init__(self, binary, login):
        self.binary = binary
        self.login = login.casefold()

    def request(self, path, _session=None):
        env = {key: value for key, value in os.environ.items()
               if key not in {'GH_TOKEN', 'GITHUB_TOKEN', 'GH_ENTERPRISE_TOKEN', 'GITHUB_ENTERPRISE_TOKEN', 'GH_DEBUG'}}
        env.update(GH_PROMPT_DISABLED='1', GH_NO_UPDATE_NOTIFIER='1')
        try:
            result = subprocess.run(
                [str(self.binary), 'api', '--hostname', 'github.com', '--method', 'GET', '--', path],
                capture_output=True, timeout=10, env=env,
            )
            if result.returncode:
                status = re.search(rb'\(HTTP ([0-9]{3})\)', result.stderr)
                detail = f' (HTTP {status[1].decode()})' if status else ''
                raise GitHubSourceError(f'GitHub CLI could not read GitHub{detail}. Check CLI sign-in and ACKO SSO access.')
            return json.loads(result.stdout)
        except (OSError, subprocess.TimeoutExpired, UnicodeError, json.JSONDecodeError):
            raise GitHubSourceError('GitHub CLI is unavailable or returned an unreadable response.') from None

    def session(self, _principal):
        account = self.request('/user')
        if str(account.get('login', '')).casefold() != self.login:
            raise GitHubSourceError('The active GitHub CLI account does not match the account configured for OWE.')
        return None

    def repository_access(self, session):
        allowed = set()
        for page in range(1, 31):
            repositories = self.request(f'/orgs/{ORG}/repos?type=all&per_page=100&page={page}', session)
            allowed.update(repo['full_name'].casefold() for repo in repositories
                           if repo.get('full_name', '').casefold().startswith(f'{ORG}/'))
            if len(repositories) < 100:
                return allowed, False
        return allowed, True
