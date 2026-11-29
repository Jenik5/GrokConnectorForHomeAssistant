"""Translation parity, extensibility and anonymous OAuth page rendering."""
import json
from pathlib import Path
from string import Formatter
import types
import unittest
from unittest.mock import patch
from test_gateway import ROOT, i18n, package
import importlib

page = importlib.import_module(package.__name__ + '.oauth_page')


def flattened(value, prefix=''):
    if isinstance(value, dict):
        return {key: child for name, entry in value.items()
                for key, child in flattened(entry, prefix + '/' + name).items()}
    return {prefix: value}


def placeholders(value):
    return {field for _, field, _, _ in Formatter().parse(value) if field is not None}


class LocalizationTests(unittest.TestCase):
    def setUp(self):
        self.catalogs = i18n.load_catalogs()

    def test_importing_oauth_page_does_not_read_the_logo(self):
        spec = importlib.util.spec_from_file_location(
            package.__name__ + '.oauth_page_import_test', ROOT / 'oauth_page.py')
        module = importlib.util.module_from_spec(spec)
        with patch.object(Path, 'read_text', side_effect=AssertionError('Disk read during OAuth page import')):
            spec.loader.exec_module(module)

    def test_all_languages_have_the_same_keys_and_placeholders(self):
        self.assertEqual(set(self.catalogs), {'en', 'ca', 'cs', 'de', 'es', 'fr', 'it', 'pl', 'sk'})
        english = flattened(json.loads((ROOT / 'strings.json').read_text(encoding='utf-8')))
        for language in self.catalogs:
            with self.subTest(language=language):
                translation = flattened(json.loads((ROOT / 'translations' / (language + '.json')).read_text(encoding='utf-8')))
                self.assertEqual(set(translation), set(english))
                self.assertEqual(set(self.catalogs[language]), set(self.catalogs['en']))
                for key in english:
                    self.assertEqual(placeholders(translation[key]), placeholders(english[key]))
                for key in self.catalogs['en']:
                    self.assertEqual(placeholders(self.catalogs[language][key]), placeholders(self.catalogs['en'][key]))
        self.assertEqual(json.loads((ROOT / 'strings.json').read_text(encoding='utf-8')),
                         json.loads((ROOT / 'translations/en.json').read_text(encoding='utf-8')))

    def test_regional_fallback_and_browser_language_preferences(self):
        for region, language in [('cs-CZ', 'cs'), ('ca-ES', 'ca'), ('es-ES', 'es'), ('fr-FR', 'fr'), ('it-IT', 'it')]:
            with self.subTest(region=region):
                self.assertEqual(i18n.choose_language(region, self.catalogs), language)
                self.assertEqual(i18n.browser_language(region + ';q=1,en;q=0.5', self.catalogs), language)
        self.assertEqual(i18n.choose_language('pt', self.catalogs), 'en')
        self.assertEqual(i18n.browser_language('de;q=0,pl-PL;q=0.8,cs;q=0.9', self.catalogs), 'cs')
        self.assertEqual(i18n.browser_language('de;q=bad,sk;q=0.5', self.catalogs), 'sk')
        self.assertEqual(i18n.text(self.catalogs, 'pt', 'tool_status'), self.catalogs['en']['tool_status'])
        extended = {**self.catalogs, 'pt': {'language_name': 'Português'}}
        self.assertEqual(i18n.choose_language('pt-PT', extended), 'pt')
        self.assertEqual(i18n.text(extended, 'pt', 'tool_status'), self.catalogs['en']['tool_status'])

    def test_public_page_escapes_values_and_discloses_counts_only(self):
        runtime = types.SimpleNamespace(catalogs=self.catalogs, language='cs',
            policy=types.SimpleNamespace(readable=['sensor.private_house'], actions=['private-action']))
        rendered = page.render_authorization(runtime,
            types.SimpleNamespace(headers={'Accept-Language': 'de-DE'}),
            'https://grok.com/callback?value=<script>', '<private-transaction>', logo=page.load_logo())
        self.assertNotIn('sensor.private_house', rendered)
        self.assertNotIn('private-action', rendered)
        self.assertNotIn('<script>', rendered)
        self.assertNotIn('<private-transaction>', rendered)
        self.assertIn('&lt;script&gt;', rendered)
        self.assertIn('<html lang="de">', rendered)
        self.assertIn('name="referrer" content="same-origin"', rendered)

    def test_generic_consent_discloses_the_broader_grant_without_entity_ids(self):
        runtime = types.SimpleNamespace(catalogs=self.catalogs, language='en', generic_tools=True,
            policy=types.SimpleNamespace(readable=['sensor.private_house'], actions=['private-action']))
        rendered = page.render_authorization(runtime,
            types.SimpleNamespace(headers={'Accept-Language': 'en'}),
            'https://grok.com/callback', 'transaction', logo=page.load_logo())
        self.assertNotIn('sensor.private_house', rendered)
        self.assertNotIn('private-action', rendered)
        self.assertIn('generic tools', rendered)
        self.assertIn('Firmware updates stay blocked', rendered)
        plain = types.SimpleNamespace(catalogs=self.catalogs, language='en', generic_tools=False,
            policy=runtime.policy)
        self.assertNotIn('generic tools', page.render_authorization(plain,
            types.SimpleNamespace(headers={'Accept-Language': 'en'}),
            'https://grok.com/callback', 'transaction', logo=page.load_logo()))

    def test_parallel_transactions_have_independent_cookie_names(self):
        self.assertNotEqual(page.transaction_cookie_name('a' * 43), page.transaction_cookie_name('b' * 43))
        self.assertNotIn('a' * 43, page.transaction_cookie_name('a' * 43))
        self.assertEqual(page.transaction_cookie_name('invalid\ntransaction'), 'grok_connector_transaction_invalid')
