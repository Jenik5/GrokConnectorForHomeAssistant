"""Generic entity tools: fixed services, allowlisted domains, opt-in only."""
import importlib
import json
import unittest
from unittest.mock import patch

from test_gateway import action, gateway, i18n, package, policy

generic = importlib.import_module(package.__name__ + '.generic')
diagnostics = importlib.import_module(package.__name__ + '.diagnostics')


def state(entity_id, value='on', **attributes):
    return type('State', (), {'entity_id': entity_id, 'state': value, 'attributes': attributes})()


class ResolveTests(unittest.TestCase):
    def test_turn_on_targets_only_allowlisted_domains(self):
        domain, service, data = generic.resolve('turn_on', {'entity_id': 'light.kitchen'})
        self.assertEqual((domain, service, data['entity_id']), ('homeassistant', 'turn_on', ['light.kitchen']))
        for entity_id in ('update.firmware', 'notify.phone', 'conversation.agent', 'scene.movie', 'input_button.reboot'):
            with self.subTest(entity_id=entity_id):
                if entity_id == 'scene.movie':
                    generic.resolve('turn_on', {'entity_id': entity_id})
                    with self.assertRaises(ValueError):
                        generic.resolve('turn_off', {'entity_id': entity_id})
                elif entity_id == 'input_button.reboot':
                    with self.assertRaises(ValueError):
                        generic.resolve('turn_on', {'entity_id': entity_id})
                    self.assertEqual(generic.resolve('press_button', {'entity_id': entity_id})[:2], ('input_button', 'press'))
                else:
                    with self.assertRaises(ValueError):
                        generic.resolve('turn_on', {'entity_id': entity_id})

    def test_services_follow_the_entity_domain_and_reject_mixed_fields(self):
        self.assertEqual(generic.resolve('set_number', {'entity_id': 'input_number.bass', 'value': 0})[:2],
                         ('input_number', 'set_value'))
        self.assertEqual(generic.resolve('set_number', {'entity_id': 'number.level', 'value': 3})[:2],
                         ('number', 'set_value'))
        self.assertEqual(generic.resolve('select_option', {'entity_id': 'input_select.mode', 'option': 'auto'})[:2],
                         ('input_select', 'select_option'))
        climate = generic.resolve('set_climate', {'entity_id': 'climate.hall', 'temperature': 21, 'hvac_mode': 'heat'})
        self.assertEqual(climate[:2], ('climate', 'set_temperature'))
        self.assertEqual(climate[2]['hvac_mode'], 'heat')
        rejected = (
            ('set_climate', {'entity_id': 'climate.hall', 'temperature': 21, 'fan_mode': 'low'}),
            ('set_climate', {'entity_id': 'climate.hall', 'hvac_mode': 'heat', 'humidity': 40}),
            ('set_climate', {'entity_id': 'climate.hall'}),
            ('set_fan', {'entity_id': 'fan.ceiling', 'percentage': 10, 'oscillating': True}),
            ('set_light', {'entity_id': 'light.kitchen', 'brightness_pct': True}),
            ('set_light', {'entity_id': 'light.kitchen', 'brightness_pct': float('nan')}),
            ('control_media', {'entity_id': 'media_player.speaker', 'action': 'play', 'volume_level': 0.2}),
            ('control_media', {'entity_id': 'media_player.speaker', 'action': 'volume_set'}),
            ('set_cover', {'entity_id': 'cover.garage', 'action': 'open', 'position': 10}),
            ('set_cover', {'entity_id': 'cover.garage', 'action': 'set_position'}),
            ('turn_on', {'entity_id': ['light.kitchen'] * 65}),
            ('turn_on', {'entity_id': 'Light.Kitchen'}),
            ('set_number', {'entity_id': 'update.firmware', 'value': 1}),
            ('todo_add_item', {'entity_id': 'todo.shopping', 'item': '  '}),
            ('toggle', {'entity_id': 'automation.night'}),
        )
        for name, arguments in rejected:
            with self.subTest(name=name, arguments=arguments), self.assertRaises(ValueError):
                generic.resolve(name, arguments)

    def test_media_cover_and_climate_map_to_one_service(self):
        self.assertEqual(generic.resolve('control_media', {
            'entity_id': ['media_player.speaker'], 'action': 'volume_set', 'volume_level': 0.25})[1], 'volume_set')
        self.assertEqual(generic.resolve('set_cover', {
            'entity_id': 'cover.garage', 'action': 'set_position', 'position': 40.0})[2]['position'], 40)
        self.assertEqual(generic.resolve('set_climate', {'entity_id': 'climate.hall', 'humidity': 35})[1], 'set_humidity')
        self.assertEqual(generic.resolve('set_fan', {'entity_id': 'fan.ceiling', 'percentage': 0})[2]['percentage'], 0)
        self.assertEqual(generic.resolve('todo_add_item', {'entity_id': 'todo.shopping', 'item': ' milk '})[2]['item'], 'milk')

    def test_status_attributes_are_allowlisted_and_the_list_is_capped(self):
        compact = generic.compact_attributes({
            'brightness': 80, 'friendly_name': 'Kitchen', 'token': 'secret',
            'current_temperature': float('nan'), 'rgb_color': (255, 0, 1), 'hvac_modes': ['heat', 'off'],
        })
        self.assertEqual(compact['brightness'], 80)
        self.assertEqual(compact['rgb_color'], [255, 0, 1])
        self.assertNotIn('token', compact)
        self.assertNotIn('friendly_name', compact)
        self.assertNotIn('current_temperature', compact)
        items = [{'entity_id': f'sensor.item_{index:04d}'} for index in range(5)]
        with patch.object(generic, 'STATUS_LIMIT', 3):
            packed = generic.package_status(list(reversed(items)))
        self.assertTrue(packed['truncated'])
        self.assertEqual([item['entity_id'] for item in packed['entities']],
                         ['sensor.item_0000', 'sensor.item_0001', 'sensor.item_0002'])
        self.assertNotIn('truncated', generic.package_status(items[:2]))

    def test_area_name_uses_the_device_area_and_hides_failures(self):
        class Record:
            def __init__(self, **kwargs):
                self.__dict__.update(kwargs)

        class Registry:
            def __init__(self, mapping):
                self.mapping = mapping

            def async_get(self, key):
                return self.mapping.get(key)

            def async_get_area(self, key):
                return self.mapping.get(key)

        entity = Record(area_id=None, device_id='device')
        registries = (Registry({'light.kitchen': entity}), Registry({'device': Record(area_id='kitchen')}),
                      Registry({'kitchen': Record(name='  Kitchen  ')}))
        self.assertEqual(generic.area_name('light.kitchen', registries), 'Kitchen')
        self.assertEqual(generic.area_name('light.kitchen', None), None)
        self.assertIsNone(generic.area_name('light.missing', registries))

        class Broken:
            def async_get(self, key):
                raise RuntimeError('PRIVATE')

        self.assertIsNone(generic.area_name('light.kitchen', (Broken(), Broken(), Broken())))

    def test_tool_schemas_reject_extra_fields_and_diagnostics_hide_targets(self):
        names = []
        for tool in generic.tool_definitions():
            names.append(tool['name'])
            self.assertFalse(tool['inputSchema']['additionalProperties'])
            self.assertRegex(tool['name'], r'^[a-z0-9_]{1,128}$')
            self.assertNotIn('Fahrenheit', tool['description'])
        self.assertEqual(len(names), 12)
        self.assertEqual(diagnostics.category('tool', 'generic_tool'), 'generic_tool')
        self.assertEqual(diagnostics.category('tool', 'light.kitchen'), 'other')


class GenericGatewayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.states = {
            'light.kitchen': state('light.kitchen', 'off', friendly_name='Kitchen', brightness=12, token='secret'),
            'climate.hall': state('climate.hall', 'heat', current_temperature=21.5, friendly_name='Hall'),
            'conversation.agent': state('conversation.agent', 'idle'),
            'sensor.outdoor': state('sensor.outdoor', '12', unit_of_measurement='°C'),
        }

        self.actions = []

        async def run_action(identifier):
            self.actions.append(identifier)

        async def run_service(domain, service, data):
            target = data.get('entity_id')
            ids = target if isinstance(target, list) else [target]
            for entity_id in ids:
                if entity_id not in self.states:
                    raise ValueError('unknown_entity')
            self.calls.append((domain, service, data))

        def list_entities(entity_ids=None, domain=None):
            include = entity_ids is not None or domain is not None
            items = []
            for entity in self.states.values():
                entity_domain = entity.entity_id.split('.', 1)[0]
                if entity_domain in generic.SKIP_READ_DOMAINS:
                    continue
                if entity_ids is not None and entity.entity_id not in entity_ids:
                    continue
                if domain and entity_domain != domain:
                    continue
                item = {'entity_id': entity.entity_id, 'state': entity.state, 'domain': entity_domain}
                if include:
                    compact = generic.compact_attributes(entity.attributes)
                    if compact:
                        item['attributes'] = compact
                items.append(item)
            return generic.package_status(items)

        self.policy = policy.Policy.from_dict({'read_entities': ['sensor.outdoor'], 'actions': [
            action('a' * 32, 'turn_on')]})
        self.gateway = gateway.Gateway(lambda entity: self.states[entity].state, run_action, self.policy,
                                       i18n.load_catalogs(), list_reader=list_entities, service_runner=run_service)
        self.session = self.gateway.open_session('grant')

    async def call(self, name, arguments=None, identifier=1):
        return await self.gateway.rpc({'jsonrpc': '2.0', 'id': identifier, 'method': 'tools/call',
                                      'params': {'name': name, 'arguments': arguments or {}}},
                                     'grant', session=self.session)

    async def test_tools_read_the_house_and_do_not_shadow_a_named_action(self):
        names = [tool['name'] for tool in self.gateway.tools()]
        self.assertIn('entities_status', names)
        self.assertIn('set_climate', names)
        self.assertEqual(names.count('turn_on'), 1)
        self.assertNotIn('turn_on', self.gateway.action_tools())
        status = self.gateway.tools()[0]
        self.assertTrue(status['annotations']['readOnlyHint'])
        self.assertIn('domain', status['inputSchema']['properties'])
        result = json.loads((await self.call('entities_status'))['result']['content'][0]['text'])
        self.assertEqual({item['entity_id'] for item in result['entities']},
                         {'light.kitchen', 'climate.hall', 'sensor.outdoor'})
        self.assertNotIn('attributes', result['entities'][0])
        filtered = json.loads((await self.call('entities_status', {'domain': 'light'}, 2))['result']['content'][0]['text'])
        self.assertEqual(filtered['entities'][0]['attributes'], {'brightness': 12})
        self.assertNotIn('token', json.dumps(filtered))
        initialized = await self.gateway.rpc({'jsonrpc': '2.0', 'id': 3, 'method': 'initialize', 'params': {}},
                                            'grant', session=self.session)
        self.assertIn('turn_on', initialized['result']['instructions'])
        self.assertIn('does not trigger', initialized['result']['instructions'])

    async def test_calls_run_once_and_unknown_or_blocked_targets_are_not_executed(self):
        first = await self.call('turn_on', {'entity_id': 'light.kitchen'})
        self.assertFalse(first['result']['isError'])
        self.assertEqual(await self.call('turn_on', {'entity_id': 'light.kitchen'}), first)
        self.assertEqual(self.calls, [('homeassistant', 'turn_on', {'entity_id': ['light.kitchen']})])
        self.assertIn('error', await self.call('turn_off', {'entity_id': 'light.kitchen'}))
        missing = await self.call('turn_on', {'entity_id': 'light.missing'}, 4)
        self.assertEqual(missing['error']['message'], 'Invalid tool parameters')
        self.assertEqual(await self.call('turn_on', {'entity_id': 'light.missing'}, 4), missing)
        blocked = await self.call('turn_on', {'entity_id': 'update.firmware'}, 5)
        self.assertIn('error', blocked)
        self.assertEqual(self.calls, [('homeassistant', 'turn_on', {'entity_id': ['light.kitchen']})])
        await self.call(next(iter(self.gateway.action_tools())), {}, 6)
        self.assertEqual(self.actions, ['a' * 32])

    async def test_execution_failures_stay_uncertain_and_hide_exception_text(self):
        async def explode(domain, service, data):
            raise RuntimeError('PRIVATE_TOKEN')
        self.gateway.service_runner = explode
        failed = await self.call('set_climate', {'entity_id': 'climate.hall', 'temperature': 20})
        self.assertTrue(failed['result']['isError'])
        self.assertNotIn('PRIVATE_TOKEN', json.dumps(failed))
        self.assertEqual(await self.call('set_climate', {'entity_id': 'climate.hall', 'temperature': 20}), failed)

    async def test_named_actions_still_reject_arguments_when_generic_tools_are_on(self):
        self.assertIn('error', await self.call('entities_status', {'domain': 'not a domain'}))
        self.gateway.service_runner = None
        self.gateway.list_reader = None
        self.assertIn('error', await self.call('turn_on', {'entity_id': 'light.kitchen'}, 8))
        self.assertIn('error', await self.call('entities_status', {'domain': 'light'}, 9))
        plain = await self.gateway.rpc({'jsonrpc': '2.0', 'id': 10, 'method': 'initialize', 'params': {}},
                                      'grant', session=self.session)
        self.assertNotIn('Do not install firmware', plain['result']['instructions'])
