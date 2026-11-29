"""Opt-in tools that target an entity the caller names.

Off unless an administrator enables them. Each tool calls one fixed Home
Assistant service for an allowlisted domain. The entity must already exist.
Firmware updates and a few internal domains cannot be called. Named actions
keep their empty argument schemas.
"""
import math
import re

from .const import MAX_ENTITIES

ENTITY_RE = re.compile(r'^[a-z_][a-z0-9_]*\.[a-z0-9_]+$')
DOMAIN_RE = re.compile(r'^[a-z_][a-z0-9_]*$')
STATUS_LIMIT = 2048

# script.turn_on starts that script. automation.turn_on enables the automation
# and does not trigger it; use a named action for automation.trigger.
# Scenes accept turn_on only. input_button is pressed, not turned on.
TURN_ON_DOMAINS = frozenset({
    'light', 'switch', 'fan', 'cover', 'climate', 'media_player', 'lock',
    'scene', 'script', 'input_boolean', 'automation', 'remote', 'siren',
    'humidifier', 'water_heater', 'vacuum', 'valve', 'timer', 'lawn_mower',
})
# Scenes have no turn_off service. input_button is pressed, not toggled.
TURN_OFF_DOMAINS = TURN_ON_DOMAINS - {'scene'}
TOGGLE_DOMAINS = frozenset({
    'light', 'switch', 'fan', 'cover', 'media_player', 'lock', 'input_boolean',
    'remote', 'siren', 'humidifier', 'valve',
})
LIGHT_DOMAINS = frozenset({'light'})
CLIMATE_DOMAINS = frozenset({'climate'})
COVER_DOMAINS = frozenset({'cover'})
FAN_DOMAINS = frozenset({'fan'})
MEDIA_DOMAINS = frozenset({'media_player'})
NUMBER_DOMAINS = frozenset({'number', 'input_number'})
SELECT_DOMAINS = frozenset({'select', 'input_select'})
BUTTON_DOMAINS = frozenset({'button', 'input_button'})
TODO_DOMAINS = frozenset({'todo'})
# update.* would install firmware. The others are not device controls.
BLOCKED_DOMAINS = frozenset({
    'update', 'tts', 'conversation', 'event', 'notify',
})
SKIP_READ_DOMAINS = frozenset({'conversation', 'tts', 'event'})

MEDIA_ACTIONS = {
    'play': ('media_play', ()),
    'pause': ('media_pause', ()),
    'stop': ('media_stop', ()),
    'play_pause': ('media_play_pause', ()),
    'next': ('media_next_track', ()),
    'previous': ('media_previous_track', ()),
    'volume_up': ('volume_up', ()),
    'volume_down': ('volume_down', ()),
    'volume_set': ('volume_set', ('volume_level',)),
    'volume_mute': ('volume_mute', ('is_volume_muted',)),
    'turn_on': ('turn_on', ()),
    'turn_off': ('turn_off', ()),
    'select_source': ('select_source', ('source',)),
}
COVER_ACTIONS = {
    'open': ('open_cover', ()),
    'close': ('close_cover', ()),
    'stop': ('stop_cover', ()),
    'set_position': ('set_cover_position', ('position',)),
}
CLIMATE_SERVICES = {
    'hvac_mode': 'set_hvac_mode',
    'fan_mode': 'set_fan_mode',
    'preset_mode': 'set_preset_mode',
    'humidity': 'set_humidity',
}
# Allowlisted attributes only. Unlisted keys (tokens, URLs, raw device payloads)
# are never copied into a tool result.
STATUS_KEYS = frozenset({
    'temperature', 'current_temperature', 'target_temp_high', 'target_temp_low',
    'hvac_action', 'hvac_modes', 'min_temp', 'max_temp', 'fan_mode', 'fan_modes',
    'preset_mode', 'preset_modes', 'humidity', 'current_humidity',
    'brightness', 'color_temp_kelvin', 'color_temp', 'rgb_color',
    'hs_color', 'supported_color_modes', 'color_mode',
    'volume_level', 'is_volume_muted', 'media_title', 'media_artist',
    'media_album_name', 'source', 'app_name', 'media_content_type',
    'current_position', 'percentage', 'percentage_step', 'oscillating',
    'min', 'max', 'step', 'min_value', 'max_value', 'native_min_value',
    'native_max_value', 'native_step', 'options', 'device_class',
    'battery_level', 'battery', 'current',
})

_ENTITY = {
    'type': 'string',
    'description': 'Home Assistant entity_id, for example light.kitchen or climate.living_room.',
}
_ENTITIES = {
    'anyOf': [
        _ENTITY,
        {'type': 'array', 'items': _ENTITY, 'minItems': 1, 'maxItems': MAX_ENTITIES},
    ],
    'description': 'One entity_id or a list of entity_ids from entities_status.',
}


def _tool(name, description, properties, required, destructive=True):
    return {
        'name': name,
        'title': name.replace('_', ' ').title(),
        'description': description,
        'inputSchema': {
            'type': 'object',
            'properties': properties,
            'required': required,
            'additionalProperties': False,
        },
        'annotations': {
            'readOnlyHint': False,
            'destructiveHint': destructive,
            'idempotentHint': False,
            'openWorldHint': True,
        },
    }


def tool_definitions():
    return [
        _tool('turn_on',
              'Turn on one or more lights, switches, fans, covers, climate devices, media players, locks, scenes, scripts, input booleans or similar entities. For an automation this enables it; it does not trigger the automation. Pass entity_id values from entities_status.',
              {'entity_id': _ENTITIES}, ['entity_id'], destructive=False),
        _tool('turn_off',
              'Turn off one or more lights, switches, fans, covers, climate devices, media players or similar entities. Scenes cannot be turned off.',
              {'entity_id': _ENTITIES}, ['entity_id']),
        _tool('toggle',
              'Toggle one or more lights, switches, fans, covers, media players or input booleans.',
              {'entity_id': _ENTITIES}, ['entity_id']),
        _tool('set_light',
              'Turn on a light and optionally set brightness or color. brightness_pct is 0-100. Use turn_on or turn_off for a plain switch.',
              {
                  'entity_id': _ENTITIES,
                  'brightness_pct': {'type': 'number', 'minimum': 0, 'maximum': 100},
                  'color_temp_kelvin': {'type': 'integer', 'minimum': 1000, 'maximum': 10000},
                  'rgb_color': {
                      'type': 'array', 'minItems': 3, 'maxItems': 3,
                      'items': {'type': 'integer', 'minimum': 0, 'maximum': 255},
                  },
                  'transition': {'type': 'number', 'minimum': 0, 'maximum': 300},
              },
              ['entity_id'], destructive=False),
        _tool('set_climate',
              'Set a climate entity. temperature uses the unit the entity already uses. Combine temperature with hvac_mode, or set exactly one of hvac_mode, fan_mode, preset_mode or humidity.',
              {
                  'entity_id': _ENTITY,
                  'temperature': {'type': 'number'},
                  'target_temp_high': {'type': 'number'},
                  'target_temp_low': {'type': 'number'},
                  'hvac_mode': {'type': 'string'},
                  'fan_mode': {'type': 'string'},
                  'preset_mode': {'type': 'string'},
                  'humidity': {'type': 'number', 'minimum': 0, 'maximum': 100},
              },
              ['entity_id'], destructive=False),
        _tool('set_cover',
              'Open, close, stop or set the position of a cover. action is open, close, stop or set_position. set_position also needs position from 0 to 100.',
              {
                  'entity_id': _ENTITIES,
                  'action': {'type': 'string', 'enum': sorted(COVER_ACTIONS)},
                  'position': {'type': 'integer', 'minimum': 0, 'maximum': 100},
              },
              ['entity_id', 'action']),
        _tool('set_fan',
              'Set exactly one of a fan percentage (0-100), preset_mode or oscillating. Use turn_on or turn_off to start or stop the fan.',
              {
                  'entity_id': _ENTITY,
                  'percentage': {'type': 'integer', 'minimum': 0, 'maximum': 100},
                  'preset_mode': {'type': 'string'},
                  'oscillating': {'type': 'boolean'},
              },
              ['entity_id'], destructive=False),
        _tool('control_media',
              'Control a media player. action is play, pause, stop, play_pause, next, previous, volume_up, volume_down, volume_set, volume_mute, turn_on, turn_off or select_source. volume_set needs volume_level from 0 to 1. volume_mute needs is_volume_muted. select_source needs source.',
              {
                  'entity_id': _ENTITIES,
                  'action': {'type': 'string', 'enum': sorted(MEDIA_ACTIONS)},
                  'volume_level': {'type': 'number', 'minimum': 0, 'maximum': 1},
                  'is_volume_muted': {'type': 'boolean'},
                  'source': {'type': 'string'},
              },
              ['entity_id', 'action'], destructive=False),
        _tool('set_number',
              'Set a number or input_number entity to a value.',
              {
                  'entity_id': _ENTITY,
                  'value': {'type': 'number'},
              },
              ['entity_id', 'value'], destructive=False),
        _tool('select_option',
              'Choose an option on a select or input_select entity.',
              {
                  'entity_id': _ENTITY,
                  'option': {'type': 'string'},
              },
              ['entity_id', 'option'], destructive=False),
        _tool('press_button',
              'Press a button or input_button entity. Some buttons reboot a device or run another disruptive action; only press one when the user clearly asks.',
              {'entity_id': _ENTITY}, ['entity_id']),
        _tool('todo_add_item',
              'Add an item to a todo entity.',
              {
                  'entity_id': _ENTITY,
                  'item': {'type': 'string', 'minLength': 1, 'maxLength': 255},
              },
              ['entity_id', 'item'], destructive=False),
    ]


GENERIC_TOOL_NAMES = frozenset(tool['name'] for tool in tool_definitions())

STATUS_SCHEMA = {
    'type': 'object',
    'properties': {
        'entity_id': {
            'anyOf': [
                {'type': 'string'},
                {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1, 'maxItems': MAX_ENTITIES},
            ],
            'description': 'Optional. Return only these entities and include their attributes.',
        },
        'domain': {
            'type': 'string',
            'description': 'Optional. Return only this domain, for example light, climate, media_player, switch or sensor, and include attributes.',
        },
    },
    'additionalProperties': False,
}


def parse_entity(value):
    if not isinstance(value, str) or len(value) > 255 or not ENTITY_RE.fullmatch(value):
        raise ValueError('invalid_entity')
    return value


def parse_entities(value):
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_ENTITIES:
        raise ValueError('invalid_entity')
    return [parse_entity(item) for item in value]


def parse_status_arguments(arguments):
    if not isinstance(arguments, dict) or set(arguments) - {'entity_id', 'domain'}:
        raise ValueError('invalid_arguments')
    entity_ids = None
    domain = None
    if 'entity_id' in arguments:
        entity_ids = parse_entities(arguments['entity_id'])
    if 'domain' in arguments:
        domain = arguments['domain']
        if not isinstance(domain, str) or not DOMAIN_RE.fullmatch(domain):
            raise ValueError('invalid_domain')
    return entity_ids, domain


def _finite(value):
    return not isinstance(value, float) or math.isfinite(value)


def compact_attributes(attributes):
    compact = {}
    if not isinstance(attributes, dict):
        return compact
    for key in STATUS_KEYS:
        if key not in attributes:
            continue
        value = attributes[key]
        if isinstance(value, str):
            compact[key] = value[:255]
        elif isinstance(value, bool):
            compact[key] = value
        elif isinstance(value, (int, float)) and not isinstance(value, bool) and _finite(value):
            compact[key] = value
        elif isinstance(value, (list, tuple)) and len(value) <= 32 and all(
                (isinstance(item, str) or isinstance(item, bool)
                 or (isinstance(item, (int, float)) and not isinstance(item, bool) and _finite(item))
                 or (isinstance(item, (list, tuple)) and len(item) <= 4
                     and all(isinstance(part, (int, float)) and not isinstance(part, bool) and _finite(part)
                             for part in item)))
                for item in value):
            compact[key] = [list(item) if isinstance(item, tuple) else item for item in value]
    return compact


def package_status(items):
    items = sorted(items, key=lambda item: item.get('entity_id', ''))
    if len(items) > STATUS_LIMIT:
        return {'entities': items[:STATUS_LIMIT], 'truncated': True}
    return {'entities': items}


def area_name(entity_id, registries):
    """Best-effort area label. registries is (entities, devices, areas) or None."""
    if not registries:
        return None
    try:
        entities, devices, areas = registries
        entity = entities.async_get(entity_id)
        if entity is None:
            return None
        area_id = getattr(entity, 'area_id', None)
        if not area_id and getattr(entity, 'device_id', None):
            device = devices.async_get(entity.device_id)
            area_id = getattr(device, 'area_id', None) if device else None
        area = areas.async_get_area(area_id) if area_id else None
        name = getattr(area, 'name', None) if area else None
        if not isinstance(name, str) or not name.strip():
            return None
        return name.strip()[:64]
    except Exception:
        return None


def _require_domains(entity_ids, allowed):
    for entity_id in entity_ids:
        domain = entity_id.split('.', 1)[0]
        if domain in BLOCKED_DOMAINS or domain not in allowed:
            raise ValueError('not_permitted')


def _optional_number(arguments, key, minimum=None, maximum=None, integer=False):
    if key not in arguments:
        return None
    value = arguments[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not _finite(value):
        raise ValueError('invalid_arguments')
    if integer and not isinstance(value, int):
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        else:
            raise ValueError('invalid_arguments')
    if minimum is not None and value < minimum:
        raise ValueError('invalid_arguments')
    if maximum is not None and value > maximum:
        raise ValueError('invalid_arguments')
    if isinstance(value, float) and abs(value) > 1e12:
        raise ValueError('invalid_arguments')
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) > 10**12:
        raise ValueError('invalid_arguments')
    return value


def _text(arguments, key, limit):
    value = arguments.get(key)
    if not isinstance(value, str) or not 1 <= len(value) <= limit or any(ord(char) < 32 for char in value):
        raise ValueError('invalid_arguments')
    return value


def _single(entity_ids):
    if len(entity_ids) != 1:
        raise ValueError('invalid_entity')
    return entity_ids[0]


def resolve(name, arguments):
    """Map a generic tool call to (domain, service, data)."""
    if name not in GENERIC_TOOL_NAMES or not isinstance(arguments, dict):
        raise ValueError('invalid_arguments')
    if name in {'turn_on', 'turn_off', 'toggle'}:
        if set(arguments) - {'entity_id'}:
            raise ValueError('invalid_arguments')
        entity_ids = parse_entities(arguments.get('entity_id'))
        allowed = {'turn_on': TURN_ON_DOMAINS, 'turn_off': TURN_OFF_DOMAINS, 'toggle': TOGGLE_DOMAINS}[name]
        _require_domains(entity_ids, allowed)
        return 'homeassistant', name, {'entity_id': entity_ids}
    if name == 'set_light':
        if set(arguments) - {'entity_id', 'brightness_pct', 'color_temp_kelvin', 'rgb_color', 'transition'}:
            raise ValueError('invalid_arguments')
        entity_ids = parse_entities(arguments.get('entity_id'))
        _require_domains(entity_ids, LIGHT_DOMAINS)
        data = {'entity_id': entity_ids}
        brightness = _optional_number(arguments, 'brightness_pct', 0, 100)
        if brightness is not None:
            data['brightness_pct'] = brightness
        kelvin = _optional_number(arguments, 'color_temp_kelvin', 1000, 10000, integer=True)
        if kelvin is not None:
            data['color_temp_kelvin'] = kelvin
        if 'rgb_color' in arguments:
            rgb = arguments['rgb_color']
            if (not isinstance(rgb, list) or len(rgb) != 3
                    or any(isinstance(part, bool) or not isinstance(part, int) or not 0 <= part <= 255
                           for part in rgb)):
                raise ValueError('invalid_arguments')
            data['rgb_color'] = rgb
        transition = _optional_number(arguments, 'transition', 0, 300)
        if transition is not None:
            data['transition'] = transition
        return 'light', 'turn_on', data
    if name == 'set_climate':
        allowed = {'entity_id', 'temperature', 'target_temp_high', 'target_temp_low',
                   'hvac_mode', 'fan_mode', 'preset_mode', 'humidity'}
        if set(arguments) - allowed:
            raise ValueError('invalid_arguments')
        entity_id = _single(parse_entities(arguments.get('entity_id')))
        _require_domains([entity_id], CLIMATE_DOMAINS)
        data = {'entity_id': entity_id}
        for key in ('temperature', 'target_temp_high', 'target_temp_low'):
            value = _optional_number(arguments, key, -50, 250)
            if value is not None:
                data[key] = value
        humidity = _optional_number(arguments, 'humidity', 0, 100)
        if humidity is not None:
            data['humidity'] = humidity
        for key in ('hvac_mode', 'fan_mode', 'preset_mode'):
            if key in arguments:
                data[key] = _text(arguments, key, 64)
        if len(data) == 1:
            raise ValueError('invalid_arguments')
        temps = [key for key in ('temperature', 'target_temp_high', 'target_temp_low') if key in data]
        modes = [key for key in CLIMATE_SERVICES if key in data]
        if temps:
            # set_temperature accepts hvac_mode. Other modes are separate services.
            if any(key in data for key in ('fan_mode', 'preset_mode', 'humidity')):
                raise ValueError('invalid_arguments')
            return 'climate', 'set_temperature', data
        if len(modes) != 1:
            raise ValueError('invalid_arguments')
        mode = modes[0]
        return 'climate', CLIMATE_SERVICES[mode], {'entity_id': entity_id, mode: data[mode]}
    if name == 'set_cover':
        if set(arguments) - {'entity_id', 'action', 'position'}:
            raise ValueError('invalid_arguments')
        entity_ids = parse_entities(arguments.get('entity_id'))
        _require_domains(entity_ids, COVER_DOMAINS)
        action = arguments.get('action')
        if action not in COVER_ACTIONS:
            raise ValueError('invalid_arguments')
        service, required = COVER_ACTIONS[action]
        data = {'entity_id': entity_ids}
        if 'position' in required:
            position = _optional_number(arguments, 'position', 0, 100, integer=True)
            if position is None:
                raise ValueError('invalid_arguments')
            data['position'] = position
        elif 'position' in arguments:
            raise ValueError('invalid_arguments')
        return 'cover', service, data
    if name == 'set_fan':
        if set(arguments) - {'entity_id', 'percentage', 'preset_mode', 'oscillating'}:
            raise ValueError('invalid_arguments')
        entity_id = _single(parse_entities(arguments.get('entity_id')))
        _require_domains([entity_id], FAN_DOMAINS)
        chosen = [key for key in ('percentage', 'preset_mode', 'oscillating') if key in arguments]
        if len(chosen) != 1:
            raise ValueError('invalid_arguments')
        if 'percentage' in arguments:
            return 'fan', 'set_percentage', {
                'entity_id': entity_id,
                'percentage': _optional_number(arguments, 'percentage', 0, 100, integer=True),
            }
        if 'preset_mode' in arguments:
            return 'fan', 'set_preset_mode', {'entity_id': entity_id, 'preset_mode': _text(arguments, 'preset_mode', 64)}
        if not isinstance(arguments.get('oscillating'), bool):
            raise ValueError('invalid_arguments')
        return 'fan', 'oscillate', {'entity_id': entity_id, 'oscillating': arguments['oscillating']}
    if name == 'control_media':
        if set(arguments) - {'entity_id', 'action', 'volume_level', 'is_volume_muted', 'source'}:
            raise ValueError('invalid_arguments')
        entity_ids = parse_entities(arguments.get('entity_id'))
        _require_domains(entity_ids, MEDIA_DOMAINS)
        action = arguments.get('action')
        if action not in MEDIA_ACTIONS:
            raise ValueError('invalid_arguments')
        service, required = MEDIA_ACTIONS[action]
        data = {'entity_id': entity_ids}
        if 'volume_level' in required:
            level = _optional_number(arguments, 'volume_level', 0, 1)
            if level is None:
                raise ValueError('invalid_arguments')
            data['volume_level'] = level
        elif 'volume_level' in arguments:
            raise ValueError('invalid_arguments')
        if 'is_volume_muted' in required:
            muted = arguments.get('is_volume_muted')
            if not isinstance(muted, bool):
                raise ValueError('invalid_arguments')
            data['is_volume_muted'] = muted
        elif 'is_volume_muted' in arguments:
            raise ValueError('invalid_arguments')
        if 'source' in required:
            data['source'] = _text(arguments, 'source', 255)
        elif 'source' in arguments:
            raise ValueError('invalid_arguments')
        return 'media_player', service, data
    if name == 'set_number':
        if set(arguments) - {'entity_id', 'value'}:
            raise ValueError('invalid_arguments')
        entity_id = _single(parse_entities(arguments.get('entity_id')))
        _require_domains([entity_id], NUMBER_DOMAINS)
        value = _optional_number(arguments, 'value')
        if value is None:
            raise ValueError('invalid_arguments')
        # input_number.set_value and number.set_value are different services.
        return entity_id.split('.', 1)[0], 'set_value', {'entity_id': entity_id, 'value': value}
    if name == 'select_option':
        if set(arguments) - {'entity_id', 'option'}:
            raise ValueError('invalid_arguments')
        entity_id = _single(parse_entities(arguments.get('entity_id')))
        _require_domains([entity_id], SELECT_DOMAINS)
        return entity_id.split('.', 1)[0], 'select_option', {
            'entity_id': entity_id, 'option': _text(arguments, 'option', 255)}
    if name == 'press_button':
        if set(arguments) - {'entity_id'}:
            raise ValueError('invalid_arguments')
        entity_id = _single(parse_entities(arguments.get('entity_id')))
        _require_domains([entity_id], BUTTON_DOMAINS)
        return entity_id.split('.', 1)[0], 'press', {'entity_id': entity_id}
    if name == 'todo_add_item':
        if set(arguments) - {'entity_id', 'item'}:
            raise ValueError('invalid_arguments')
        entity_id = _single(parse_entities(arguments.get('entity_id')))
        _require_domains([entity_id], TODO_DOMAINS)
        item = _text(arguments, 'item', 255).strip()
        if not item:
            raise ValueError('invalid_arguments')
        return 'todo', 'add_item', {'entity_id': entity_id, 'item': item}
    raise ValueError('invalid_arguments')
