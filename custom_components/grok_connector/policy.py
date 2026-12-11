"""Explicitly selected entities and administrator-authored HA actions."""
from dataclasses import dataclass, field
import json
import math
import re
from .const import MAX_ENTITIES

PARAMETER_NAME = re.compile(r'[a-z][a-z0-9_]{0,31}')
# Names HA itself injects into script/template scope; a client must not set them.
RESERVED_PARAMETERS = frozenset({
    'this','trigger','context','wait','repeat','response','state','entity_id',
    'action','service','target','device_id','area_id','floor_id','label_id','domain',
})
PARAMETER_TYPES = ('number','integer','string','boolean')
MAX_PARAMETERS = 8
MAX_STRING_LENGTH = 1024
SPEC_KEYS = {'type','description','required','default','minimum','maximum','enum','max_length'}

def _is_number(value):
    return (isinstance(value,(int,float)) and not isinstance(value,bool)
            and abs(value) <= 1e12 and math.isfinite(value))

def _is_integer(value):
    return isinstance(value,int) and not isinstance(value,bool) and abs(value) <= 10**12

def parse_parameter_value(spec,value):
    """Strictly validate one client-supplied value against a normalised spec."""
    kind = spec['type']
    if kind == 'boolean':
        if not isinstance(value,bool):
            raise PolicyError('invalid_parameters')
        return value
    if kind == 'string':
        if not isinstance(value,str) or len(value) > spec['max_length'] or any(
                ord(c) < 32 or ord(c) == 127 for c in value):
            raise PolicyError('invalid_parameters')
        if 'enum' in spec and value not in spec['enum']:
            raise PolicyError('invalid_parameters')
        return value
    if kind == 'integer':
        if isinstance(value,float) and value.is_integer():
            value = int(value)
        if not _is_integer(value):
            raise PolicyError('invalid_parameters')
    elif not _is_number(value):
        raise PolicyError('invalid_parameters')
    if not spec['minimum'] <= value <= spec['maximum']:
        raise PolicyError('invalid_parameters')
    return int(value) if isinstance(value,float) and value.is_integer() else value

def normalize_parameters(raw):
    """Validate administrator-declared tool parameters and fill in defaults.

    Returns {name: spec}. Specs are bounded JSON scalars only; they never carry
    templates, so a client cannot influence anything but script variables.
    """
    if raw is None or raw == '' or raw == {}:
        return {}
    if not isinstance(raw,dict) or len(raw) > MAX_PARAMETERS:
        raise PolicyError('invalid_parameters')
    result = {}
    for name,spec in raw.items():
        if (not isinstance(name,str) or not PARAMETER_NAME.fullmatch(name)
                or name in RESERVED_PARAMETERS or not isinstance(spec,dict)
                or set(spec) - SPEC_KEYS):
            raise PolicyError('invalid_parameters')
        kind = spec.get('type','number')
        description = spec.get('description','')
        required = spec.get('required',False)
        if (kind not in PARAMETER_TYPES or not isinstance(description,str) or len(description) > 300
                or not isinstance(required,bool)):
            raise PolicyError('invalid_parameters')
        item = {'type':kind,'required':required}
        if description:
            item['description'] = description
        if kind in ('number','integer'):
            if set(spec) & {'enum','max_length'}:
                raise PolicyError('invalid_parameters')
            check = _is_integer if kind == 'integer' else _is_number
            if not {'minimum','maximum'} <= set(spec):
                raise PolicyError('invalid_parameters')
            minimum,maximum = spec['minimum'],spec['maximum']
            if not check(minimum) or not check(maximum) or minimum > maximum:
                raise PolicyError('invalid_parameters')
            item['minimum'],item['maximum'] = minimum,maximum
        else:
            if set(spec) & {'minimum','maximum'}:
                raise PolicyError('invalid_parameters')
            if kind == 'string':
                length = spec.get('max_length',255)
                if not _is_integer(length) or not 1 <= length <= MAX_STRING_LENGTH:
                    raise PolicyError('invalid_parameters')
                item['max_length'] = length
                if 'enum' not in spec:
                    raise PolicyError('invalid_parameters')
                if 'enum' in spec:
                    enum = spec['enum']
                    if (not isinstance(enum,list) or not 1 <= len(enum) <= 32
                            or any(not isinstance(v,str) or not v or len(v) > length
                                   or any(ord(c) < 32 or ord(c) == 127 for c in v)
                                   or has_template(v) for v in enum)
                            or len(set(enum)) != len(enum)):
                        raise PolicyError('invalid_parameters')
                    item['enum'] = list(enum)
            elif set(spec) & {'enum','max_length'}:
                raise PolicyError('invalid_parameters')
        if 'default' in spec:
            if required:
                raise PolicyError('invalid_parameters')
            try:
                item['default'] = parse_parameter_value(item,spec['default'])
            except PolicyError:
                raise PolicyError('invalid_parameters') from None
        result[name] = item
    return result

def parameter_schema(specs):
    """JSON Schema (MCP inputSchema) for normalised parameter specs."""
    properties,required = {},[]
    for name,spec in specs.items():
        prop = {'type':spec['type']}
        if 'description' in spec:
            prop['description'] = spec['description']
        if spec['type'] in ('number','integer'):
            prop['minimum'],prop['maximum'] = spec['minimum'],spec['maximum']
        if 'max_length' in spec:
            prop['maxLength'] = spec['max_length']
        if 'enum' in spec:
            prop['enum'] = list(spec['enum'])
        if 'default' in spec:
            prop['default'] = spec['default']
        properties[name] = prop
        if spec['required']:
            required.append(name)
    schema = {'type':'object','properties':properties,'additionalProperties':False}
    if required:
        schema['required'] = required
    return schema

def parse_arguments(specs,arguments):
    """Return script variables for client arguments; reject anything undeclared."""
    if not isinstance(arguments,dict) or set(arguments) - set(specs):
        raise PolicyError('invalid_parameters')
    variables = {}
    for name,spec in specs.items():
        if name in arguments:
            variables[name] = parse_parameter_value(spec,arguments[name])
        elif spec['required']:
            raise PolicyError('invalid_parameters')
        elif 'default' in spec:
            variables[name] = spec['default']
    return variables

def has_template(value):
    if isinstance(value,str):
        return any(marker in value for marker in ('{{','{%','{#'))
    if isinstance(value,dict):
        return any(has_template(k) or has_template(v) for k,v in value.items())
    if isinstance(value,list):
        return any(has_template(v) for v in value)
    return False


def _fixed_fields(value):
    routing = {'action','service','service_template','action_template','target',
               'entity_id','device_id','area_id','floor_id','label_id','scene',
               'domain','response_variable'}
    if isinstance(value,list):
        for item in value:
            _fixed_fields(item)
    elif isinstance(value,dict):
        for key,item in value.items():
            if has_template(key) or (key in routing and has_template(item)):
                raise PolicyError('invalid_parameters')
            _fixed_fields(item)


def validate_fixed_routing(sequence):
    """Reject dynamic routing/action structures throughout native HA blocks.

    Called HA scripts/services remain administrator code and must follow the
    same rule internally; their implementation is not introspected here.
    """
    if not isinstance(sequence,list):
        raise PolicyError('invalid_parameters')
    for step in sequence:
        if not isinstance(step,dict):
            raise PolicyError('invalid_parameters')
        _fixed_fields(step)
        for key in ('data','data_template'):
            if key in step and not isinstance(step[key],dict):
                raise PolicyError('invalid_parameters')
        for key in ('sequence','parallel','then','else','default'):
            if key in step:
                validate_fixed_routing(step[key])
        if 'choose' in step:
            if not isinstance(step['choose'],list):
                raise PolicyError('invalid_parameters')
            for choice in step['choose']:
                if not isinstance(choice,dict):
                    raise PolicyError('invalid_parameters')
                validate_fixed_routing(choice.get('sequence',[]))
        if 'repeat' in step:
            if not isinstance(step['repeat'],dict):
                raise PolicyError('invalid_parameters')
            validate_fixed_routing(step['repeat'].get('sequence',[]))


class PolicyError(ValueError):
    """Stable translation key without household data."""

def entity_list(value):
    if not isinstance(value,list) or len(value) > MAX_ENTITIES:
        raise PolicyError('invalid_selection')
    if any(not isinstance(item,str) or len(item) > 255
           or not re.fullmatch(r'[a-z_][a-z0-9_]*\.[a-z0-9_]+',item) for item in value):
        raise PolicyError('invalid_selection')
    return tuple(sorted(set(value)))

@dataclass(frozen=True)
class Action:
    id: str
    name: str
    description: str
    sequence_json: str
    icon: str | None = field(default=None,compare=False)
    parameters_json: str = '{}'

    @classmethod
    def from_dict(cls,data):
        required = {'id','name','description','sequence'}
        if not isinstance(data,dict) or not required <= set(data) or set(data) - required - {'icon','parameters'}:
            raise PolicyError('invalid_action')
        icon = data.get('icon')
        if icon == '':
            icon = None
        if icon is not None and (not isinstance(icon,str) or len(icon) > 160
                or not re.fullmatch(r'[a-z][a-z0-9_]*:[a-z0-9][a-z0-9_-]*',icon)):
            raise PolicyError('invalid_action')
        identifier,name,description,sequence = (data[key] for key in ('id','name','description','sequence'))
        if (not isinstance(identifier,str) or not re.fullmatch(r'[a-f0-9]{32}',identifier)
                or not isinstance(name,str) or not 1 <= len(name.strip()) <= 80
                or not isinstance(description,str) or len(description) > 500
                or any(ord(c) < 32 for c in name)
                or not isinstance(sequence,list) or not 1 <= len(sequence) <= 100
                or not all(isinstance(step,dict) for step in sequence)):
            raise PolicyError('invalid_action')
        try:
            encoded = json.dumps(sequence,sort_keys=True,ensure_ascii=False,allow_nan=False)
        except (TypeError,ValueError,RecursionError):
            raise PolicyError('invalid_action') from None
        if len(encoded.encode('utf-8')) > 65536:
            raise PolicyError('invalid_action')
        parameters = normalize_parameters(data.get('parameters'))
        if parameters:
            validate_fixed_routing(sequence)
        try:
            parameters_json = json.dumps(parameters and data.get('parameters'),sort_keys=True,
                                         ensure_ascii=False,allow_nan=False)
        except (TypeError,ValueError,RecursionError):
            raise PolicyError('invalid_action') from None
        try:
            parameter_size = len(parameters_json.encode('utf-8'))
        except UnicodeError:
            raise PolicyError('invalid_parameters') from None
        if parameter_size > 16384:
            raise PolicyError('invalid_parameters')
        return cls(identifier,name.strip(),description,encoded,icon,parameters_json)

    @property
    def sequence(self):
        return json.loads(self.sequence_json)

    @property
    def parameters(self):
        """Declared raw parameter spec (empty for actions without parameters)."""
        return json.loads(self.parameters_json)

    @property
    def parameter_specs(self):
        return normalize_parameters(self.parameters)

    def as_dict(self):
        data = {'id':self.id,'name':self.name,'description':self.description,'sequence':self.sequence}
        if self.parameters_json != '{}':
            data['parameters'] = self.parameters
        if self.icon is not None:
            data['icon'] = self.icon
        return data

@dataclass(frozen=True)
class Policy:
    readable: tuple[str,...]
    actions: tuple[Action,...] = ()

    @classmethod
    def from_dict(cls,data):
        readable = entity_list(data.get('read_entities',[]))
        actions = data.get('actions',[])
        if not isinstance(actions,list) or len(actions) > 64:
            raise PolicyError('invalid_action')
        parsed = tuple(Action.from_dict(action) for action in actions)
        if len({action.id for action in parsed}) != len(parsed):
            raise PolicyError('invalid_action')
        return cls(readable,parsed)

    def as_dict(self):
        return {'read_entities':list(self.readable),'actions':[action.as_dict() for action in self.actions]}
