"""Runtime permission/lifecycle tests. HA storage and script engine are stand-ins."""
import ast
import asyncio
import base64
import copy
import hashlib
import json
from pathlib import Path
import sys
import threading
import types
import unittest
from unittest.mock import patch
from test_gateway import ROOT, action, gateway, i18n, package, policy
import importlib

security = importlib.import_module(package.__name__ + '.security')
const = importlib.import_module(package.__name__ + '.const')
generic = importlib.import_module(package.__name__ + '.generic')


class FakeScript:
    def __init__(self, hass, sequence, name, domain, **kwargs):
        self.hass, self.sequence = hass, sequence
        self.stopped, self.unloaded = 0, False

    async def async_run(self, *, context):
        self.hass.executed.append(copy.deepcopy(self.sequence))

    async def async_stop(self):
        self.stopped += 1

    async def async_unload(self):
        self.unloaded = True
        await self.async_stop()


async def validate(hass, sequence):
    hass.validated.append(copy.deepcopy(sequence))
    if any(step.get('invalid') for step in sequence):
        raise ValueError('Invalid configured action')
    return copy.deepcopy(sequence)


source = ROOT / '__init__.py'
tree = ast.parse(source.read_text(encoding='utf-8'))
tree.body = [node for node in tree.body if not isinstance(node, (ast.Import, ast.ImportFrom))]
namespace = {'asyncio': asyncio, 'copy': copy, 'time': __import__('time'), 'Context': object,
    'cv': types.SimpleNamespace(SCRIPT_SCHEMA=copy.deepcopy), 'Script': FakeScript,
    'async_validate_actions_config': validate, 'DOMAIN': const.DOMAIN, 'VERSION': const.VERSION,
    'Policy': policy.Policy, 'Gateway': gateway.Gateway, 'OAuthAuthority': security.OAuthAuthority,
    'choose_language': i18n.choose_language, 'load_catalogs': i18n.load_catalogs, 'emit': lambda *a, **kw: None,
    'SKIP_READ_DOMAINS': generic.SKIP_READ_DOMAINS, 'area_name': generic.area_name,
    'compact_attributes': generic.compact_attributes, 'package_status': generic.package_status}
exec(compile(tree, str(source), 'exec'), namespace)


class SetupTests(unittest.IsolatedAsyncioTestCase):
    async def test_logo_is_read_once_off_the_event_loop_before_registering_views(self):
        expected_path = ROOT / 'brand/icon.svg'
        expected_logo = expected_path.read_text(encoding='utf-8')
        loop_thread = threading.get_ident()
        reads = []
        registrations = []
        original_read_text = Path.read_text

        def read_text(path, *args, **kwargs):
            reads.append((path, threading.get_ident()))
            return original_read_text(path, *args, **kwargs)

        async def register_editor(hass):
            registrations.append(('editor', hass))

        def register_views(hass, *, logo):
            registrations.append(('views', hass, logo))

        hass = types.SimpleNamespace(async_add_executor_job=asyncio.to_thread)
        modules = {
            package.__name__ + '.http': types.SimpleNamespace(register_views=register_views),
            package.__name__ + '.frontend': types.SimpleNamespace(async_register_editor=register_editor),
        }
        with (patch.dict(sys.modules, modules),
              patch.dict(namespace, {'__package__': package.__name__}),
              patch.object(Path, 'read_text', read_text)):
            self.assertTrue(await namespace['async_setup'](hass, {}))
        self.assertEqual([path for path, _ in reads], [expected_path])
        self.assertNotEqual(reads[0][1], loop_thread)
        self.assertEqual(registrations, [('editor', hass), ('views', hass, expected_logo)])


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.saved = []
        async def save(value):
            self.saved.append(value)
        self.hass = types.SimpleNamespace(config=types.SimpleNamespace(language='en'),
            states=types.SimpleNamespace(get=lambda entity: None), executed=[], validated=[])
        self.entry = types.SimpleNamespace(data={'public_url': 'https://test-house.ui.nabu.casa',
            'language': 'en', 'read_entities': ['light.example'], 'actions': [action()]}, options={})
        self.runtime = namespace['Runtime'](self.hass, self.entry, types.SimpleNamespace(async_save=save), None, i18n.load_catalogs())
        self.runtime.scripts = await self.runtime.make_scripts(self.runtime.policy)
        auth = self.runtime.authority
        self.client = auth.register({'redirect_uris': ['https://grok.com/oauth/callback']})['client_id']
        verifier = 'v' * 64
        transaction = auth.begin({'client_id': self.client, 'redirect_uri': 'https://grok.com/oauth/callback',
            'response_type': 'code', 'state': 'state', 'resource': auth.resource,
            'code_challenge_method': 'S256',
            'code_challenge': base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')})
        _, code, _ = auth.approve(transaction, auth.pair())
        self.tokens = auth.token({'grant_type': 'authorization_code', 'client_id': self.client,
            'redirect_uri': 'https://grok.com/oauth/callback', 'resource': auth.resource,
            'code': code, 'code_verifier': verifier})
        self.principal = auth.authenticate('Bearer ' + self.tokens['access_token'])
        self.session = self.runtime.gateway.open_session(self.principal)

    async def test_ha_validation_prepares_the_original_generic_sequence(self):
        self.assertEqual(self.hass.validated, [action()['sequence']])
        await self.runtime.gateway.rpc({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
            'params': {'name': 'action_' + 'a' * 32}}, self.principal)
        self.assertEqual(self.hass.executed, [action()['sequence']])

    async def test_language_change_preserves_access_and_action_objects(self):
        scripts = self.runtime.scripts
        self.entry.options = {**self.entry.data, 'language': 'cs'}
        await self.runtime.apply_options(self.entry)
        self.assertTrue(self.runtime.principal_active(self.principal))
        self.assertIs(self.runtime.scripts, scripts)
        self.assertEqual(self.runtime.gateway.language, 'cs')
        self.assertEqual(self.saved, [])

    async def test_icon_change_preserves_access_scripts_and_retry_cache(self):
        scripts = self.runtime.scripts
        self.runtime.gateway.replies['example'] = ('existing', 'reply')
        self.entry.options = {**self.entry.data, 'actions': [{**action(), 'icon': 'mdi:garage'}]}
        await self.runtime.apply_options(self.entry)
        self.assertTrue(self.runtime.principal_active(self.principal))
        self.assertIs(self.runtime.scripts, scripts)
        self.assertEqual(self.runtime.gateway.replies['example'], ('existing', 'reply'))
        self.assertTrue(self.runtime.gateway.session_active(self.session, self.principal))
        self.assertEqual(self.saved, [])

    async def test_policy_change_revokes_access_and_unloads_old_actions(self):
        old_script = self.runtime.scripts['a' * 32]
        self.entry.options = {**self.entry.data, 'read_entities': ['sensor.example'],
            'actions': [action('b' * 32, 'Run script', [{'action': 'script.turn_on', 'target': {'entity_id': 'script.example'}}])]}
        await self.runtime.apply_options(self.entry)
        self.assertFalse(self.runtime.principal_active(self.principal))
        self.assertTrue(old_script.unloaded)
        self.assertEqual(set(self.runtime.scripts), {'b' * 32})
        self.assertIn(self.client, self.runtime.authority.clients)
        self.assertEqual(self.saved[-1]['grants'], {})
        self.assertEqual(self.runtime.gateway.sessions, {})

    async def test_policy_change_preserves_access_when_enabled(self):
        old_script = self.runtime.scripts['a' * 32]
        self.entry.options = {**self.entry.data, 'preserve_access': True, 'read_entities': ['sensor.example'],
            'actions': [action('b' * 32, 'Run script', [{'action': 'script.turn_on', 'target': {'entity_id': 'script.example'}}])]}
        await self.runtime.apply_options(self.entry)
        self.assertTrue(self.runtime.principal_active(self.principal))
        self.assertTrue(old_script.unloaded)
        self.assertEqual(set(self.runtime.scripts), {'b' * 32})
        self.assertEqual(self.runtime.policy.readable, ('sensor.example',))
        self.assertNotEqual(self.saved[-1]['grants'], {})
        # Sessions still restart so Grok lists the new tools on its next initialize.
        self.assertEqual(self.runtime.gateway.sessions, {})
        self.assertIn('Run script', {tool.get('title') for tool in self.runtime.gateway.tools()})
        refreshed = self.runtime.authority.token({'grant_type': 'refresh_token', 'client_id': self.client,
            'refresh_token': self.tokens['refresh_token'], 'resource': self.runtime.authority.resource})
        self.assertIsNotNone(self.runtime.authority.authenticate('Bearer ' + refreshed['access_token']))

    async def test_enabling_the_option_alone_neither_revokes_nor_reloads_actions(self):
        scripts = self.runtime.scripts
        self.entry.options = {**self.entry.data, 'preserve_access': True}
        await self.runtime.apply_options(self.entry)
        self.assertTrue(self.runtime.principal_active(self.principal))
        self.assertIs(self.runtime.scripts, scripts)
        self.assertTrue(self.runtime.gateway.session_active(self.session, self.principal))
        self.assertEqual(self.saved, [])

    async def test_revoke_stops_actions_and_invalidates_pairing_and_pending_codes(self):
        self.runtime.pair()
        await self.runtime.revoke()
        self.assertFalse(self.runtime.principal_active(self.principal))
        self.assertIsNone(self.runtime.authority.pair_hash)
        self.assertEqual(self.runtime.authority.pending, {})
        self.assertEqual(self.runtime.authority.codes, {})
        self.assertGreater(self.runtime.scripts['a' * 32].stopped, 0)
        self.assertFalse(self.runtime.scripts['a' * 32].unloaded)
        self.assertIn(self.client, self.runtime.authority.clients)
        self.assertEqual(self.runtime.gateway.sessions, {})

    async def test_unload_stops_scripts_and_prevents_new_commands(self):
        await self.runtime.stop()
        self.assertFalse(self.runtime.principal_active(self.principal))
        self.assertTrue(self.runtime.scripts['a' * 32].unloaded)
        self.assertEqual(self.runtime.gateway.sessions, {})

    async def test_invalid_new_sequence_does_not_replace_active_policy(self):
        original = self.runtime.policy
        self.entry.options = {**self.entry.data, 'actions': [action(sequence=[{'invalid': True}])]}
        with self.assertRaises(ValueError):
            await self.runtime.apply_options(self.entry)
        self.assertEqual(self.runtime.policy, original)
        self.assertTrue(self.runtime.principal_active(self.principal))

    async def test_concurrent_options_updates_are_serialized(self):
        first = types.SimpleNamespace(data=self.entry.data, options={**self.entry.data, 'actions': []})
        second = types.SimpleNamespace(data=self.entry.data, options={**self.entry.data, 'language': 'de'})
        await asyncio.gather(self.runtime.apply_options(first), self.runtime.apply_options(second))
        self.assertEqual(self.runtime.gateway.language, 'de')
        self.assertEqual(set(self.runtime.scripts), {'a' * 32})
        self.assertFalse(self.runtime.principal_active(self.principal))

    async def test_policy_transition_blocks_new_pairing_and_command_access(self):
        await self.runtime.gateway.lock.acquire()
        self.entry.options = {**self.entry.data, 'actions': []}
        pending = asyncio.create_task(self.runtime.apply_options(self.entry))
        for _ in range(10):
            await asyncio.sleep(0)
            if not self.runtime.accepting:
                break
        self.assertFalse(self.runtime.accepting)
        self.assertFalse(self.runtime.principal_active(self.principal))
        with self.assertRaises(ValueError):
            self.runtime.pair()
        self.runtime.gateway.lock.release()
        await pending
        self.assertTrue(self.runtime.accepting)
        self.assertIsInstance(self.runtime.pair(), str)

    async def test_generic_tools_stay_off_until_explicitly_enabled(self):
        scripts = self.runtime.scripts
        self.assertFalse(self.runtime.generic_tools)
        self.assertIsNone(self.runtime.gateway.service_runner)
        self.assertNotIn('turn_on', {tool['name'] for tool in self.runtime.gateway.tools()})
        for value in (False, 'true', 1, None):
            self.entry.options = {**self.entry.data, 'generic_tools': value}
            await self.runtime.apply_options(self.entry)
            self.assertFalse(self.runtime.generic_tools)
            self.assertTrue(self.runtime.principal_active(self.principal))
        self.assertIs(self.runtime.scripts, scripts)
        self.assertEqual(self.saved, [])
        self.entry.options = {**self.entry.data, 'generic_tools': True}
        await self.runtime.apply_options(self.entry)
        self.assertTrue(self.runtime.generic_tools)
        self.assertIs(self.runtime.scripts, scripts)
        self.assertFalse(self.runtime.principal_active(self.principal))
        self.assertEqual(self.runtime.gateway.sessions, {})
        self.assertEqual(self.saved[-1]['grants'], {})
        self.assertIn('set_climate', {tool['name'] for tool in self.runtime.gateway.tools()})

    async def test_preserved_generic_tools_read_and_call_only_existing_entities(self):
        class FakeState:
            def __init__(self, entity_id, value, attributes=None):
                self.entity_id, self.state, self.attributes = entity_id, value, attributes or {}
        states = {
            'light.kitchen': FakeState('light.kitchen', 'off', {'friendly_name': 'Kitchen', 'brightness': 40, 'token': 'secret'}),
            'conversation.agent': FakeState('conversation.agent', 'idle'),
            'update.firmware': FakeState('update.firmware', 'off'),
        }
        calls = []

        async def async_call(domain, service, data, blocking=True, context=None):
            calls.append((domain, service, copy.deepcopy(data)))

        self.hass.states = types.SimpleNamespace(get=lambda entity: states.get(entity), async_all=lambda: list(states.values()))
        self.hass.services = types.SimpleNamespace(async_call=async_call)
        self.entry.options = {**self.entry.data, 'generic_tools': True, 'preserve_access': True}
        await self.runtime.apply_options(self.entry)
        self.assertTrue(self.runtime.principal_active(self.principal))
        self.assertFalse(self.runtime.gateway.session_active(self.session, self.principal))
        session = self.runtime.gateway.open_session(self.principal)
        listed = await self.runtime.gateway.rpc({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
            'params': {'name': 'entities_status'}}, self.principal, session=session)
        payload = json.loads(listed['result']['content'][0]['text'])
        self.assertEqual([item['entity_id'] for item in payload['entities']], ['light.kitchen', 'update.firmware'])
        self.assertNotIn('attributes', payload['entities'][0])
        filtered = await self.runtime.gateway.rpc({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
            'params': {'name': 'entities_status', 'arguments': {'domain': 'light'}}}, self.principal, session=session)
        light = json.loads(filtered['result']['content'][0]['text'])['entities'][0]
        self.assertEqual(light['attributes'], {'brightness': 40})
        self.assertNotIn('secret', filtered['result']['content'][0]['text'])
        turned = await self.runtime.gateway.rpc({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
            'params': {'name': 'turn_on', 'arguments': {'entity_id': 'light.kitchen'}}}, self.principal, session=session)
        self.assertFalse(turned['result']['isError'])
        self.assertEqual(calls, [('homeassistant', 'turn_on', {'entity_id': ['light.kitchen']})])
        blocked = await self.runtime.gateway.rpc({'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
            'params': {'name': 'turn_on', 'arguments': {'entity_id': 'update.firmware'}}}, self.principal, session=session)
        missing = await self.runtime.gateway.rpc({'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
            'params': {'name': 'turn_on', 'arguments': {'entity_id': 'light.missing'}}}, self.principal, session=session)
        self.assertIn('error', blocked)
        self.assertIn('error', missing)
        self.assertEqual(calls, [('homeassistant', 'turn_on', {'entity_id': ['light.kitchen']})])
        self.entry.options = {**self.entry.options, 'generic_tools': False, 'preserve_access': False}
        await self.runtime.apply_options(self.entry)
        self.assertFalse(self.runtime.generic_tools)
        self.assertFalse(self.runtime.principal_active(self.principal))
        self.assertIsNone(self.runtime.gateway.service_runner)
