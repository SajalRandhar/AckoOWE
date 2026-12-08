"""Synthetic tests for Bifrost model discovery and the local OpenCode catalog."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests import demo_env  # noqa: F401 - isolate discovery configuration before import
from owe.discovery import llm


class BifrostCatalog(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = Path(self.temp.name) / 'opencode'
        self.config.mkdir()
        self.env = patch.dict(os.environ, {'XDG_CONFIG_HOME': self.temp.name})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.cache = patch.object(llm, '_cache', {'at': 0, 'ids': [], 'error': None, 'identity': None})
        self.cache.start()
        self.addCleanup(self.cache.stop)
        self.key = patch.object(llm, 'bifrost_key', return_value='sk-bf-testkey12345')
        self.key.start()
        self.addCleanup(self.key.stop)

    def write_config(self, key='sk-bf-testkey12345', base=None):
        config = {'provider': {'bifrost': {
            'options': {'baseURL': base or llm.settings.bifrost_url + '/openai', 'apiKey': key},
            'models': {'vultr/model-a': {}, 'vultr/model-b': {}, 'openai/model-c': {},
                       'disabled': {'disabled': True}, 'alias': {'modelID': 'vultr/model-d'}},
        }}}
        (self.config / 'opencode.jsonc').write_text('// setup\n' + json.dumps(config, indent=2).replace('\n}', ',\n}'))

    def test_combines_gateway_and_matching_opencode_config(self):
        self.write_config()
        with patch.object(llm, '_request', return_value={'data': [{'id': 'openai/model-c'}, {'id': 'xai/model-e'}]}), \
             patch.object(llm, 'default_model', return_value='openai/model-c'), \
             patch.object(llm, 'qualification', return_value=(False, 'not verified', None)):
            catalog = llm.catalog()
            models = {m['id']: m for m in catalog['models']}
            self.assertEqual(set(models), {'vultr/model-a', 'vultr/model-b', 'vultr/model-d', 'openai/model-c', 'xai/model-e'})
            self.assertTrue(models['vultr/model-a']['configured_only'])
            self.assertFalse(models['vultr/model-a']['qualified'])
            self.assertFalse(models['openai/model-c']['configured_only'])
            self.assertEqual(llm.validate_selection('bifrost', 'vultr/model-a')['model'], 'vultr/model-a')

    def test_different_key_or_gateway_never_adds_models(self):
        for key, base in [('sk-bf-otherkey123', None), ('sk-bf-testkey12345', 'https://other.example/openai')]:
            with self.subTest(key=key, base=base):
                self.write_config(key, base)
                with patch.object(llm, '_request', return_value={'data': [{'id': 'listed'}]}):
                    self.assertEqual(llm.available_models(force=True), (['listed'], None))

    def test_failed_gateway_does_not_use_configured_models(self):
        self.write_config()
        with patch.object(llm, '_request', side_effect=llm.LLMError('Bifrost did not accept the key (401).')):
            self.assertEqual(llm.available_models(), ([], 'Bifrost did not accept the key (401).'))

    def test_key_change_invalidates_cached_gateway_models(self):
        with patch.object(llm, '_request', side_effect=[{'data': [{'id': 'first'}]}, {'data': [{'id': 'second'}]}]) as request:
            self.assertEqual(llm.available_models()[0], ['first'])
            self.key.stop()
            with patch.object(llm, 'bifrost_key', return_value='sk-bf-secondkey12'):
                self.assertEqual(llm.available_models()[0], ['second'])
            self.assertEqual(request.call_count, 2)

    def test_bad_config_does_not_break_gateway_listing(self):
        (self.config / 'opencode.json').write_text('{ invalid')
        with patch.object(llm, '_request', return_value={'data': [{'id': 'listed'}]}):
            self.assertEqual(llm.available_models(), (['listed'], None))


if __name__ == '__main__':
    unittest.main()
