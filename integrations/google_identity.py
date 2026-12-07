import base64
import hashlib
import json
from dataclasses import dataclass, field
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from config.settings import Settings
from core.identity import Principal, employee_from_claims
from integrations.https import verified_tls_context


@dataclass(frozen=True)
class GoogleGrant:
    token: str = field(default='', repr=False)
    scopes: frozenset[str] = frozenset()

    def for_scope(self, scope: str) -> str:
        return self.token if scope in self.scopes else ''


class GoogleIdentity:
    def __init__(self, settings: Settings):
        self.settings = settings
        try:
            from google.auth.transport.requests import Request as GoogleRequest
            from google.oauth2.id_token import verify_oauth2_token
        except ImportError as exc:
            raise ValueError('Install requirements-platform.txt for Google sign-in.') from exc
        self.tls_context = verified_tls_context()
        self.verify_token = verify_oauth2_token
        self.google_request = GoogleRequest

    @property
    def callback(self):
        return self.settings.google_callback

    def login_url(self, state: str, nonce: str, verifier: str, *, data_scopes: tuple[str, ...] = ()) -> str:
        scope = ' '.join(('openid', 'email', 'profile', *data_scopes))
        return self.authorization_url(state, nonce, verifier, {'scope': scope})

    def data_url(self, state: str, nonce: str, verifier: str, employee: Principal, data_scopes: tuple[str, ...]) -> str:
        return self.authorization_url(state, nonce, verifier, {
            'scope': ' '.join(('openid', 'email', 'profile', *data_scopes)),
            'login_hint': employee.id.removeprefix('google:'),
        })

    def authorization_url(self, state: str, nonce: str, verifier: str, options: dict) -> str:
        domains = self.settings.allowed_workspace_domains
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        return 'https://accounts.google.com/o/oauth2/v2/auth?' + urlencode({
            'client_id': self.settings.client_id, 'redirect_uri': self.callback,
            'response_type': 'code', 'state': state,
            'nonce': nonce, 'hd': domains[0] if len(domains) == 1 else '*',
            'code_challenge_method': 'S256', 'code_challenge': challenge, **options,
        })

    def exchange_login(self, code: str, nonce: str, verifier: str) -> tuple[Principal, GoogleGrant]:
        principal, tokens = self.exchange_tokens(code, nonce, verifier)
        grant = GoogleGrant(tokens.get('access_token') or '', frozenset(tokens.get('scope', '').split()))
        return principal, grant

    def exchange_tokens(self, code: str, nonce: str, verifier: str) -> tuple[Principal, dict]:
        body = urlencode({
            'code': code, 'client_id': self.settings.client_id,
            'client_secret': self.settings.client_secret, 'redirect_uri': self.callback,
            'grant_type': 'authorization_code', 'code_verifier': verifier,
        }).encode()
        with urlopen(Request('https://oauth2.googleapis.com/token', data=body), timeout=8, context=self.tls_context) as response:
            tokens = json.load(response)
        claims = self.verify_token(tokens['id_token'], self.google_request(), self.settings.client_id)
        return employee_from_claims(claims, self.settings.allowed_workspace_domains, nonce), tokens
