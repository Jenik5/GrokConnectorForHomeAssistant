"""Runtime permission/lifecycle tests. HA storage and script engine are stand-ins."""
import ast
import asyncio
import base64
import copy
import hashlib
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
responses = importlib.import_module(package.__name__ + '.responses')


class FakeScript:
    def __init__(self, hass, sequence, name, domain, **kwargs):
        self.hass, self.sequence = hass, sequence
        self.stopped, self.unloaded = 0, False

    async def async_run(self, run_variables=None, *, context):
        self.hass.run_variables = getattr(self.hass, 'run_variables', []) + [copy.deepcopy(run_variables)]
        self.hass.executed.append(copy.deepcopy(self.sequence))
        return getattr(self.hass, 'script_result', None)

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
    'script_response': responses.script_response,
    'choose_language': i18n.choose_language, 'load_catalogs': i18n.load_catalogs, 'emit': lambda *a, **kw: None}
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

    async def test_script_stop_response_reaches_mcp_without_internal_variables(self):
        payload = {'success': False, 'code': 1, 'message': 'Condition was not met.'}
        self.hass.script_result = types.SimpleNamespace(service_response=payload,
            variables={'PRIVATE_INTERNAL_VALUE': 'not exported'})
        result = await self.runtime.gateway.rpc({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
            'params': {'name': 'action_' + 'a' * 32}}, self.principal, session=self.session)
        self.assertEqual(result['result']['structuredContent'], payload)
        self.assertNotIn('PRIVATE_INTERNAL_VALUE', str(result))
        self.assertFalse(result['result']['isError'])

    async def test_configured_service_response_reaches_mcp(self):
        script = self.runtime.scripts['a' * 32]
        script.sequence = [{'action': 'script.example', 'response_variable': 'script_result'}]
        payload = {'success': True, 'code': 0, 'message': 'Completed.'}
        self.hass.script_result = types.SimpleNamespace(service_response=None,
            variables={'script_result': payload, 'unrelated': 'PRIVATE_INTERNAL_VALUE'})
        result = await self.runtime.gateway.rpc({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
            'params': {'name': 'action_' + 'a' * 32}}, self.principal, session=self.session)
        self.assertEqual(result['result']['structuredContent'], payload)
        self.assertNotIn('PRIVATE_INTERNAL_VALUE', str(result))
        self.assertEqual(len(self.hass.executed), 1)

    async def test_bot_option_does_not_expand_policy_or_revoke_normal_grok_grants(self):
        original_policy = self.runtime.policy
        for flag in (True, False):
            self.entry.options = {**self.entry.data, 'grok_bot':flag}
            await self.runtime.apply_options(self.entry)
            self.assertIs(self.runtime.authority.grok_bot, flag)
            self.assertEqual(self.runtime.policy, original_policy)
            self.assertTrue(self.runtime.principal_active(self.principal))
            self.assertEqual(self.runtime.gateway.sessions, {})

    async def test_simultaneous_policy_and_bot_change_follow_existing_preservation_choice(self):
        self.entry.options = {**self.entry.data, 'grok_bot':True,
            'preserve_access':True, 'read_entities':['sensor.added']}
        await self.runtime.apply_options(self.entry)
        self.assertTrue(self.runtime.authority.grok_bot)
        self.assertTrue(self.runtime.principal_active(self.principal))
        self.assertEqual(self.runtime.policy.readable, ('sensor.added',))

    async def test_parameter_values_are_passed_to_ha_without_replacing_fixed_sequence(self):
        spec={'brightness':{'type':'integer','minimum':0,'maximum':100,'default':100}}
        item={**action(),'parameters':spec}
        self.entry.options={**self.entry.data,'actions':[item],'preserve_access':True}
        await self.runtime.apply_options(self.entry)
        session=self.runtime.gateway.open_session(self.principal)
        await self.runtime.gateway.rpc({'jsonrpc':'2.0','id':1,'method':'tools/call',
            'params':{'name':'action_'+'a'*32,'arguments':{'brightness':66}}},self.principal,session=session)
        self.assertEqual(self.hass.run_variables[-1],{'brightness':66})
        self.assertEqual(self.hass.executed[-1],action()['sequence'])
        # Changing a parameter schema remains a permission change by default.
        self.entry.options={**self.entry.data,'actions':[item]}
        self.entry.options['actions'][0]['parameters']['brightness']['maximum']=90
        self.entry.options['actions'][0]['parameters']['brightness']['default']=90
        await self.runtime.apply_options(self.entry)
        self.assertFalse(self.runtime.principal_active(self.principal))
        self.assertEqual(self.runtime.gateway.replies,{})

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
