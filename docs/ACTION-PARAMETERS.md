# Bounded parameters for named actions

In **Configure → Actions**, edit a named action and fill the optional
**Parameters** object. This is a per-action permission, not a generic service
tool. Existing actions remain argument-free until explicitly configured.

## Example: one fixed light, brightness from 0 to 100

Parameters (use the object editor's YAML view):

```yaml
brightness:
  type: integer
  minimum: 0
  maximum: 100
  default: 100
  description: Brightness in percent
```

Action sequence (replace the literal entity ID as administrator):

```yaml
- action: light.turn_on
  target:
    entity_id: light.example
  data:
    brightness_pct: "{{ brightness }}"
```

Grok can call the action with `{"brightness": 66}`. It cannot change the target
or service. Values outside 0–100, undeclared keys, numeric strings, booleans as
numbers and fractional values for an integer are rejected before execution.
Omitting brightness uses the declared default of 100.

## Other supported declarations

```yaml
enabled:
  type: boolean
  default: false
mode:
  type: string
  enum: [warm, cool]
  default: warm
temperature:
  type: number
  minimum: 16
  maximum: 28
  required: true
```

Each action accepts at most eight named scalar parameters. Names match
`[a-z][a-z0-9_]{0,31}` and cannot shadow HA context or routing names such as
`this`, `trigger`, `context`, `wait`, `repeat`, `response`, `entity_id`, `service`
or `target`. Numbers require explicit finite min/max within ±1e12. Text requires
an enum of 1–32 nonempty choices, a maximum length up to 1024 (default 255), and
no control characters or template markers. Unconstrained strings, lists and
objects are not accepted as values. Declarations have a 16 KiB UTF-8 limit.

Use either `required: true` or a default, not both. Optional values without a
default are omitted from the run variables; the administrator must handle their
absence in the sequence. Parameter descriptions are optional (up to 300 chars).

## Fixed routing and trusted administrator code

For actions with parameters, the connector rejects templates in services
(`action`, `service`, legacy `service_template`), targets and routing fields
(`entity_id`, device/area/floor/label IDs, domain, scene), response-variable names
and dictionary keys. Whole-data templates and templated action lists are also
rejected. The check applies throughout nested branches, loops and parallel
blocks. Literal routing remains authored by the administrator; templates may
use bounded parameters in ordinary data values such as brightness or setpoint.

The connector does not inspect the implementation of a called Home Assistant
script, automation, shell command or custom integration. These are trusted
administrator code, as with existing named actions. Keep targets and services
fixed inside them too: **do not forward a parameter into an entity/service
selector in a called script**. The connector does not claim to sandbox arbitrary
HA service implementations. Parameter-free actions retain their prior behavior.

## Permissions, retries and privacy

Changing declarations is a permission change. By default it revokes access and
requires pairing again. The existing **Keep access after changes** option may
explicitly preserve grants; sessions/retry replies are reset and clients must
reload their tool list. Removed parameters stop being accepted.

The MCP input schema exposes the allowed fields, types and bounds; the server
also validates them independently. `entities_status` takes no parameters. Values
are passed to HA as `run_variables`, never parsed as templates by the connector.

Within an MCP session, the same request ID with equivalent normalized arguments
(including omitted defaults, numeric equivalents and tool aliases) returns the
cached result. Reusing the ID with different values is rejected without another
execution. Use a new request ID for a new intentional command. Without a session
header, the existing lack of request deduplication remains unchanged.

Values are not added to diagnostic logs or exception replies. Script response
data and existing uncertain-execution handling remain supported.

This feature is based on the proposal in issue #17, tightened to require numeric
bounds, enumerated text choices and fixed routing. Automated tests use HA/aiohttp
adapters; they do not prove live HA editor/Grok/Tesla behavior.
