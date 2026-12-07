import base64
import hashlib
import json
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import HTTPSHandler, Request, build_opener

from integrations.bifrost import NoRedirect
from integrations.github_trace import GitHubSourceError, ORG, github_request
from integrations.https import verified_tls_context


class GitHubIdentity:
    def __init__(self, settings):
        self.client_id = settings.github_client_id
        self.client_secret = settings.github_client_secret
        self.installation_id = settings.github_installation_id
        self.callback = settings.origin + '/auth/github/callback'

    def authorization_url(self, state, verifier):
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        return 'https://github.com/login/oauth/authorize?' + urlencode({
            'client_id': self.client_id, 'redirect_uri': self.callback, 'scope': 'offline_access',
            'state': state, 'code_challenge': challenge, 'code_challenge_method': 'S256',
        })

    def exchange(self, code, verifier):
        grant = self.token_request(code=code, code_verifier=verifier, redirect_uri=self.callback)
        user = github_request('/user', grant['access_token'])
        login = user.get('login')
        if not login:
            raise GitHubSourceError('GitHub did not return a user identity.')
        self.verify_installation(grant['access_token'])
        return login, grant

    def verify_installation(self, token):
        data = github_request(f'/user/installations/{self.installation_id}/repositories?per_page=1', token)
        repositories = data.get('repositories', [])
        if not repositories or repositories[0].get('owner', {}).get('login', '').casefold() != ORG:
            raise GitHubSourceError('GitHub returned no ackotech repositories for this employee and app installation.')

    def repository_access(self, token):
        permitted = set()
        for page in range(1, 11):
            response = github_request(f'/user/installations/{self.installation_id}/repositories?per_page=100&page={page}', token)
            repositories = response.get('repositories', [])
            permitted.update(item['full_name'].casefold() for item in repositories
                             if item.get('owner', {}).get('login', '').casefold() == ORG and item.get('full_name'))
            if len(repositories) < 100 or len(permitted) >= response.get('total_count', 1001):
                return permitted, False
        return permitted, True

    def refresh(self, token):
        return self.token_request(grant_type='refresh_token', refresh_token=token)

    def token_request(self, **params):
        body = urlencode({'client_id': self.client_id, 'client_secret': self.client_secret, **params}).encode()
        request = Request('https://github.com/login/oauth/access_token', data=body, headers={'Accept': 'application/json'})
        try:
            with build_opener(NoRedirect(), HTTPSHandler(context=verified_tls_context())).open(request, timeout=10) as response:
                grant = json.loads(response.read(16_000))
            if not (isinstance(grant, dict) and grant.get('access_token') and grant.get('refresh_token')
                    and isinstance(grant.get('expires_in'), int) and grant['expires_in'] > 0):
                raise ValueError
        except (URLError, TimeoutError, ValueError):
            raise GitHubSourceError('GitHub authorization is incomplete. Connect GitHub again.') from None
        return grant
