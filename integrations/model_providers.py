from integrations.bifrost import BifrostGateway


class ClaudeGateway(BifrostGateway):
    name = 'Anthropic'

    def headers(self, key: str) -> dict:
        return {**super().headers(key), 'anthropic-version': '2023-06-01'}

    def complete(self, key: str, model: str, instructions: str, prompt: str) -> str:
        result = self.request(key, 'messages', {
            'model': model, 'max_tokens': 2048, 'system': instructions,
            'messages': [{'role': 'user', 'content': prompt}],
        })
        try:
            content = ''.join(block['text'] for block in result['content'] if block['type'] == 'text')
        except (KeyError, TypeError):
            content = ''
        if not content:
            raise ValueError('Anthropic returned no usable cluster output.')
        return content


def configured_gateways(settings, bifrost=None, *, timeout=None) -> dict:
    timeout = settings.bifrost_timeout if timeout is None else timeout
    options = {
        'bifrost': lambda: bifrost or BifrostGateway(settings.bifrost_url, timeout),
        'openai': lambda: BifrostGateway('https://api.openai.com/v1', timeout, name='OpenAI'),
        'anthropic': lambda: ClaudeGateway('https://api.anthropic.com/v1', timeout, name='Anthropic'),
        'gemini': lambda: BifrostGateway('https://generativelanguage.googleapis.com/v1beta/openai', timeout, name='Gemini'),
        'compatible': lambda: BifrostGateway(settings.compatible_url, timeout, name='Compatible endpoint'),
    }
    return {provider: create() for provider, create in options.items()
            if provider in settings.model_providers and (provider != 'bifrost' or settings.bifrost_enabled)}
