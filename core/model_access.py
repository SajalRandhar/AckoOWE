import re
from dataclasses import dataclass

from core.identity import Principal


@dataclass(frozen=True)
class ModelSelection:
    provider: str
    model: str


def credential_status(accounts, employee: Principal, *, demo=False, providers=('bifrost',)) -> dict:
    if demo:
        model = 'demo/pulse-classifier'
        return {'connected': True, 'models': [model], 'selected_model': model, 'provider': 'bifrost', 'demo': True, 'providers': {}}
    available = providers
    models_by_provider = {}
    for provider in available:
        stored = accounts.credential(employee.id, provider)
        models_by_provider[provider] = stored[1] if stored else []
    preferred_provider = accounts.provider_preference(employee.id)
    connected = [provider for provider, models in models_by_provider.items() if models]
    provider = preferred_provider or next(iter(connected), next(iter(available), 'bifrost'))
    models = models_by_provider.get(provider, [])
    preferred = accounts.model_preference(employee.id)
    model = preferred if preferred in models else next(iter(models), None)
    return {'connected': bool(model), 'models': models, 'selected_model': model, 'provider': provider, 'demo': demo,
            'providers': {key: {'models': choices, 'connected': bool(choices)} for key, choices in models_by_provider.items()}}


class ModelAccess:
    def __init__(self, accounts, gateways, encryption_key: str):
        try:
            from cryptography.fernet import Fernet
        except ImportError as exc:
            raise ValueError('Install requirements-platform.txt for API key setup.') from exc
        try:
            self.vault = Fernet(encryption_key.encode())
        except ValueError:
            raise ValueError('OWE_CREDENTIAL_ENCRYPTION_KEY is not a valid Fernet key.') from None
        self.accounts = accounts
        self.gateways = gateways

    def status(self, employee: Principal) -> dict:
        return credential_status(self.accounts, employee, providers=tuple(self.gateways))

    def connect(self, employee: Principal, key: str, provider='bifrost') -> dict:
        gateway = self.gateways.get(provider)
        if gateway is None:
            raise ValueError('This provider is disabled by workspace policy.')
        pattern = r'sk-bf-[A-Za-z0-9_-]{8,250}' if provider == 'bifrost' else r'[!-~]{8,512}'
        if not isinstance(key, str) or not re.fullmatch(pattern, key):
            raise ValueError('Enter a valid API key for this provider.')
        models = gateway.models(key)
        current = self.status(employee)
        self.accounts.save_credential(employee.id, self.vault.encrypt(key.encode()), models, provider)
        if not current['connected']:
            self.accounts.prefer_model(employee.id, models[0], provider)
        return self.status(employee)

    def _selected_credential(self, employee: Principal, provider: str, model: str) -> bytes:
        if not isinstance(provider, str) or provider not in self.gateways:
            raise ValueError('Choose a connected model provider.')
        stored = self.accounts.credential(employee.id, provider)
        if not stored or not isinstance(model, str) or model not in stored[1]:
            raise ValueError('Choose a model available to your key.')
        return stored[0]

    def validate_selection(self, employee: Principal, provider: str, model: str) -> ModelSelection:
        self._selected_credential(employee, provider, model)
        return ModelSelection(provider, model)

    def complete(self, employee: Principal, provider: str, model: str, instructions: str, prompt: str) -> str:
        ciphertext = self._selected_credential(employee, provider, model)
        from cryptography.fernet import InvalidToken
        try:
            key = self.vault.decrypt(ciphertext).decode()
        except InvalidToken:
            raise ValueError('Reconnect your API key in Settings.') from None
        return self.gateways[provider].complete(key, model, instructions, prompt)
