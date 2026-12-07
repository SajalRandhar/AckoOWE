import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit


MODEL_PROVIDERS = ('bifrost', 'openai', 'anthropic', 'gemini', 'compatible')


def https_endpoint(value: str) -> bool:
    base = urlsplit(value)
    return bool(base.scheme == 'https' and base.hostname and not (base.username or base.password or base.query or base.fragment))


@dataclass(frozen=True)
class Settings:
    environment: str = 'local'
    host: str = '127.0.0.1'
    port: int = 8775
    origin: str = 'http://127.0.0.1:8775'
    database: Path = Path('.owe/platform.sqlite3')
    auth_mode: str = 'demo'
    workspace_domain: str = ''
    workspace_domains: tuple[str, ...] = ()
    client_id: str = ''
    client_secret: str = field(default='', repr=False)
    google_callback_path: str = '/auth/callback'
    session_ttl: int = 28800
    bifrost_enabled: bool = False
    bifrost_url: str = 'https://lpu-hack.ackodev.com/openai'
    bifrost_timeout: int = 8
    trace_model_timeout: int = 90
    model_providers: tuple[str, ...] = ('bifrost',)
    compatible_url: str = ''
    encryption_key: str = field(default='', repr=False)
    bigquery_project: str = ''
    bigquery_view: str = ''
    bigquery_location: str = ''
    bigquery_service_account: str = ''
    bigquery_service_account_file: Path | None = field(default=None, repr=False)
    drive_file_id: str = ''
    sheets_file_id: str = ''
    discovery_repository: Path | None = None
    trace_repo_model_provider: str = ''
    github_client_id: str = ''
    github_client_secret: str = field(default='', repr=False)
    github_installation_id: str = ''
    github_cli_binary: Path | None = None
    github_cli_email: str = ''
    github_cli_login: str = ''
    github_mcp_binary: Path | None = None

    @property
    def allowed_workspace_domains(self) -> tuple[str, ...]:
        return self.workspace_domains or ((self.workspace_domain,) if self.workspace_domain else ())

    @property
    def google_callback(self) -> str:
        return self.origin + self.google_callback_path

    def validate(self):
        if self.environment not in {'local', 'staging', 'production'} or self.auth_mode not in {'demo', 'google'}:
            raise ValueError('Set a supported OWE_ENV and OWE_AUTH_MODE.')
        origin = urlsplit(self.origin)
        if not origin.hostname or origin.path or origin.query or origin.fragment or origin.username or origin.password:
            raise ValueError('OWE_PUBLIC_ORIGIN must be an origin without a path or credentials.')
        loopback = origin.hostname in {'127.0.0.1', 'localhost', '::1'}
        if origin.scheme != 'https' and not (self.environment == 'local' and loopback and origin.scheme == 'http'):
            raise ValueError('OWE_PUBLIC_ORIGIN requires HTTPS outside local loopback.')
        if self.auth_mode == 'demo' and (self.environment != 'local' or not loopback or self.host != '127.0.0.1'):
            raise ValueError('Demo sign-in is restricted to local loopback.')
        if self.discovery_repository and (self.environment != 'local' or not loopback or self.host != '127.0.0.1'):
            raise ValueError('A local discovery checkout is only supported for this single-operator loopback harness.')
        github_fields = (self.github_client_id, self.github_installation_id, self.github_client_secret)
        if any(github_fields):
            if (not all(github_fields) or self.auth_mode != 'google' or not self.github_installation_id.isdecimal()
                    or not self.encryption_key):
                raise ValueError('Set the GitHub App client ID, secret and installation ID with Google sign-in and credential encryption.')
        if any((self.github_cli_binary, self.github_cli_email, self.github_cli_login)):
            if (self.environment != 'local' or not loopback or self.host != '127.0.0.1'
                    or self.auth_mode != 'google' or not self.github_cli_email or not self.github_cli_login
                    or not self.github_cli_binary or not self.github_cli_binary.is_absolute()
                    or not self.github_cli_binary.is_file() or not os.access(self.github_cli_binary, os.X_OK)):
                raise ValueError('GitHub CLI requires local loopback, Google sign-in, an operator email and GitHub login, and an absolute executable path.')
        if self.github_mcp_binary and (not self.github_mcp_binary.is_absolute()
                                       or not self.github_mcp_binary.is_file()
                                       or not os.access(self.github_mcp_binary, os.X_OK)):
            raise ValueError('OWE_GITHUB_MCP_BINARY must be an absolute path to an executable file.')
        if self.trace_repo_model_provider and (not (self.discovery_repository or self.github_client_id or self.github_cli_binary)
                                                or self.auth_mode != 'google'
                                                or self.trace_repo_model_provider not in self.model_providers):
            raise ValueError('OWE_TRACE_REPO_MODEL_PROVIDER requires a Git source and an enabled model provider.')
        if self.google_callback_path not in {'/auth/callback', '/api/auth/callback'}:
            raise ValueError('OWE_GOOGLE_CALLBACK_PATH must be /auth/callback or /api/auth/callback.')
        if self.auth_mode == 'google' and not all((self.allowed_workspace_domains, self.client_id, self.client_secret)):
            raise ValueError('Google sign-in requires approved Workspace domains, client ID and client secret.')
        if any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+', domain)
               for domain in self.allowed_workspace_domains):
            raise ValueError('Configure exact Google Workspace domains without wildcards.')
        if not self.model_providers or any(provider not in MODEL_PROVIDERS for provider in self.model_providers):
            raise ValueError('OWE_MODEL_PROVIDERS must list supported provider IDs.')
        enabled_models = any(provider != 'bifrost' or self.bifrost_enabled for provider in self.model_providers)
        if self.auth_mode == 'google' and enabled_models and not self.encryption_key:
            raise ValueError('Enabled model providers require a credential encryption key.')
        if self.bifrost_enabled and (self.auth_mode != 'google' or not https_endpoint(self.bifrost_url)):
            raise ValueError('Bifrost setup requires Google sign-in and an HTTPS gateway endpoint.')
        if 'compatible' in self.model_providers and not https_endpoint(self.compatible_url):
            raise ValueError('OWE_COMPATIBLE_MODEL_BASE_URL must be an administrator-configured HTTPS endpoint.')
        if self.bigquery_project or self.bigquery_view or self.bigquery_location:
            project_pattern = r'[a-z][a-z0-9-]{4,28}[a-z0-9]'
            if (self.auth_mode != 'google' or not re.fullmatch(project_pattern, self.bigquery_project)
                    or not re.fullmatch(project_pattern + r'\.[a-zA-Z0-9_]+\.[a-zA-Z0-9_]+', self.bigquery_view)
                    or (self.bigquery_location and not re.fullmatch(r'[a-zA-Z0-9-]{2,30}', self.bigquery_location))):
                raise ValueError('BigQuery access checks require Google sign-in, an execution project, and an approved project.dataset.view.')
        if self.bigquery_service_account and (
                not self.bigquery_project or not re.fullmatch(
                    r'[a-zA-Z0-9_-]+@[a-z0-9-]+\.iam\.gserviceaccount\.com', self.bigquery_service_account)):
            raise ValueError('Managed BigQuery checks require a configured approved view and a service account email.')
        if self.bigquery_service_account_file and (
                self.environment != 'local' or not loopback or self.host != '127.0.0.1'
                or not self.bigquery_service_account or not self.bigquery_service_account_file.is_absolute()):
            raise ValueError('OWE_BIGQUERY_SERVICE_ACCOUNT_FILE requires a local loopback app, a managed BigQuery identity and an absolute path.')
        for file_id in (self.drive_file_id, self.sheets_file_id):
            if file_id and (self.auth_mode != 'google' or not re.fullmatch(r'[A-Za-z0-9_-]{1,160}', file_id)):
                raise ValueError('Drive and Sheets access checks require Google sign-in and approved file IDs.')
        if not (1 <= self.port <= 65535 and 300 <= self.session_ttl <= 86400 and 1 <= self.bifrost_timeout <= 30):
            raise ValueError('Port, session TTL or Bifrost timeout is outside the supported range.')
        if not 5 <= self.trace_model_timeout <= 180:
            raise ValueError('OWE_TRACE_MODEL_TIMEOUT_SECONDS must be between 5 and 180.')


def google_client_file(path: Path, callback: str) -> tuple[str, str]:
    try:
        document = json.loads(path.expanduser().read_text())
        client = document['web']
        client_id = client['client_id']
        client_secret = client['client_secret']
        redirects = client['redirect_uris']
        if not all(isinstance(value, str) and value.strip() for value in (client_id, client_secret)):
            raise ValueError
        if not isinstance(redirects, list):
            raise ValueError
    except (OSError, KeyError, TypeError, ValueError):
        raise ValueError('OWE_GOOGLE_CLIENT_FILE must reference a readable Google OAuth Web application JSON file.') from None
    if callback not in redirects:
        raise ValueError('The Google OAuth client file must include OWE_PUBLIC_ORIGIN plus OWE_GOOGLE_CALLBACK_PATH as an authorized redirect URI.')
    return client_id, client_secret


def load_settings(env_file: Path | None = None) -> Settings:
    values = {}
    if env_file:
        for line_number, raw in enumerate(env_file.read_text().splitlines(), 1):
            line = raw.strip()
            if not line or line.startswith('#'):
                continue
            key, separator, value = line.partition('=')
            if not separator or not key.startswith('OWE_') or key != key.strip():
                raise ValueError(f'Invalid configuration entry on line {line_number}.')
            values[key] = value.strip()
    values.update(os.environ)

    def get(name, default=''):
        return values.get(f'OWE_{name}', default)

    def integer(name, default):
        try:
            return int(get(name, str(default)))
        except ValueError:
            raise ValueError(f'OWE_{name} must be an integer.') from None

    bifrost = get('BIFROST_ENABLED', 'false').lower()
    if bifrost not in {'true', 'false'}:
        raise ValueError('OWE_BIFROST_ENABLED must be true or false.')
    port = integer('PORT', 8775)
    origin = get('PUBLIC_ORIGIN', f'http://127.0.0.1:{port}').rstrip('/')
    auth_mode = get('AUTH_MODE', 'demo')
    bigquery_key_path = get('BIGQUERY_SERVICE_ACCOUNT_FILE')
    callback_path = get('GOOGLE_CALLBACK_PATH', '/auth/callback')
    client_id, client_secret = get('GOOGLE_CLIENT_ID'), get('GOOGLE_CLIENT_SECRET')
    client_path = get('GOOGLE_CLIENT_FILE')
    if client_path:
        if auth_mode != 'google':
            raise ValueError('Set OWE_AUTH_MODE=google to use OWE_GOOGLE_CLIENT_FILE.')
        if client_id or client_secret:
            raise ValueError('Use either OWE_GOOGLE_CLIENT_FILE or the Google client ID and secret settings.')
        client_id, client_secret = google_client_file(Path(client_path), origin + callback_path)
    settings = Settings(
        environment=get('ENV', 'local'), host=get('HOST', '127.0.0.1'), port=port,
        origin=origin,
        database=Path(get('STATE_DB', '.owe/platform.sqlite3')),
        auth_mode=auth_mode, workspace_domain=get('WORKSPACE_DOMAIN').lower(),
        workspace_domains=tuple(dict.fromkeys(part.strip() for part in get('WORKSPACE_DOMAINS').lower().split(',') if part.strip())),
        client_id=client_id, client_secret=client_secret, google_callback_path=callback_path,
        session_ttl=integer('SESSION_TTL_SECONDS', 28800), bifrost_enabled=bifrost == 'true',
        bifrost_url=get('BIFROST_BASE_URL', 'https://lpu-hack.ackodev.com/openai').rstrip('/'),
        bifrost_timeout=integer('BIFROST_TIMEOUT_SECONDS', 8), encryption_key=get('CREDENTIAL_ENCRYPTION_KEY'),
        trace_model_timeout=integer('TRACE_MODEL_TIMEOUT_SECONDS', 90),
        model_providers=tuple(dict.fromkeys(part.strip() for part in get('MODEL_PROVIDERS', 'bifrost').split(',') if part.strip())),
        compatible_url=get('COMPATIBLE_MODEL_BASE_URL').rstrip('/'),
        bigquery_project=get('BIGQUERY_PROJECT'),
        bigquery_view=get('BIGQUERY_APPROVED_VIEW'),
        bigquery_location=get('BIGQUERY_LOCATION'),
        bigquery_service_account=get('BIGQUERY_SERVICE_ACCOUNT'),
        bigquery_service_account_file=Path(bigquery_key_path).expanduser() if bigquery_key_path else None,
        drive_file_id=get('GOOGLE_DRIVE_FILE_ID'), sheets_file_id=get('GOOGLE_SHEETS_FILE_ID'),
        discovery_repository=Path(get('DISCOVERY_REPO')).expanduser().resolve() if get('DISCOVERY_REPO') else None,
        trace_repo_model_provider=get('TRACE_REPO_MODEL_PROVIDER'),
        github_client_id=get('GITHUB_CLIENT_ID'), github_client_secret=get('GITHUB_CLIENT_SECRET'),
        github_installation_id=get('GITHUB_INSTALLATION_ID'),
        github_cli_binary=Path(get('GITHUB_CLI_BINARY')).expanduser() if get('GITHUB_CLI_BINARY') else None,
        github_cli_email=get('GITHUB_CLI_EMAIL').casefold(), github_cli_login=get('GITHUB_CLI_LOGIN'),
        github_mcp_binary=Path(get('GITHUB_MCP_BINARY')).expanduser() if get('GITHUB_MCP_BINARY') else None,
    )
    settings.validate()
    return settings
