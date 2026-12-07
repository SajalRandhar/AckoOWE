import json
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from integrations.https import verified_tls_context


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class BifrostGateway:
    def __init__(self, base_url: str, timeout: int, *, name='Bifrost'):
        self.base_url = base_url
        self.timeout = timeout
        self.name = name

    def headers(self, key: str) -> dict:
        return {'Authorization': f'Bearer {key}', 'Accept': 'application/json', 'Content-Type': 'application/json'}

    def request(self, key: str, path: str, payload: dict | None = None) -> dict:
        request = Request(f'{self.base_url}/{path}', data=json.dumps(payload).encode() if payload is not None else None,
                          headers=self.headers(key))
        try:
            with build_opener(NoRedirect(), HTTPSHandler(context=verified_tls_context())).open(request, timeout=self.timeout) as response:
                return json.loads(response.read(1024 * 1024))
        except HTTPError as exc:
            if exc.code in {401, 403}:
                raise ValueError(f'{self.name} did not accept the API key.') from None
            raise ValueError(f'{self.name} could not complete the request. Try again shortly.') from None
        except (URLError, TimeoutError, ValueError):
            raise ValueError(f'{self.name} could not complete the request. Try again shortly.') from None

    def models(self, key: str) -> list[str]:
        try:
            payload = self.request(key, 'models')
            models = {item['id'] for item in payload['data'] if isinstance(item.get('id'), str)}
        except (TypeError, KeyError, AttributeError):
            raise ValueError(f'{self.name} returned an unreadable model list.') from None
        if not models:
            raise ValueError(f'{self.name} returned no models for the API key.')
        return sorted(models)

    def complete(self, key: str, model: str, instructions: str, prompt: str) -> str:
        result = self.request(key, 'chat/completions', {
            'model': model, 'messages': [{'role': 'system', 'content': instructions}, {'role': 'user', 'content': prompt}],
        })
        try:
            content = result['choices'][0]['message']['content']
        except (TypeError, KeyError, IndexError):
            raise ValueError(f'{self.name} returned no usable cluster output.') from None
        if not isinstance(content, str) or not content:
            raise ValueError(f'{self.name} returned no usable cluster output.')
        return content
