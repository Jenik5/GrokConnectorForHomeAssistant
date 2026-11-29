"""Independent HA runtime for selected entities and configured actions."""
import asyncio
import copy
import time

from homeassistant.core import Context
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import Script, async_validate_actions_config
from homeassistant.helpers.storage import Store

from .const import DOMAIN, VERSION
from .diagnostics import emit
from .gateway import Gateway
from .generic import SKIP_READ_DOMAINS, area_name, compact_attributes, package_status
from .i18n import choose_language, load_catalogs
from .policy import Policy
from .security import OAuthAuthority


class Runtime:
    def __init__(self, hass, entry, store, saved, catalogs):
        self.hass, self.store, self.catalogs = hass, store, catalogs
        self.active, self.token_lock, self.limits = True, asyncio.Lock(), {}
        self.accepting = True
        self.configuration_lock = asyncio.Lock()
        self.authority = OAuthAuthority(entry.data['public_url'], saved)
        settings = entry.options or entry.data
        self.policy = Policy.from_dict(settings)
        self.language = choose_language(settings.get('language',hass.config.language),catalogs)
        self.scripts = {}
        # Missing or non-boolean values stay off. Existing grants are unchanged
        # until an administrator saves this option.
        self.generic_tools = settings.get('generic_tools') is True

        def read_state(entity):
            state = hass.states.get(entity)
            return state.state if state else None

        def read_attribute(entity, attribute):
            state = hass.states.get(entity)
            return state.attributes.get(attribute) if state else None

        def registries():
            try:
                from homeassistant.helpers import area_registry, device_registry, entity_registry
                return (entity_registry.async_get(hass), device_registry.async_get(hass),
                        area_registry.async_get(hass))
            except Exception:
                return None

        def list_entities(entity_ids=None, domain=None):
            include_attributes = entity_ids is not None or domain is not None
            wanted = set(entity_ids) if entity_ids else None
            loaded = registries()
            items = []
            for state in hass.states.async_all():
                entity_id = state.entity_id
                if not isinstance(entity_id, str):
                    continue
                entity_domain = entity_id.split('.', 1)[0]
                if entity_domain in SKIP_READ_DOMAINS:
                    continue
                if wanted is not None and entity_id not in wanted:
                    continue
                if domain and entity_domain != domain:
                    continue
                attributes = state.attributes or {}
                item = {
                    'entity_id': entity_id,
                    'name': str(attributes.get('friendly_name') or entity_id)[:255],
                    'domain': entity_domain,
                    'state': state.state if isinstance(state.state, str) else 'unavailable',
                }
                unit = attributes.get('unit_of_measurement')
                if isinstance(unit, str):
                    item['unit'] = unit[:64]
                area = area_name(entity_id, loaded)
                if area:
                    item['area'] = area
                if include_attributes:
                    compact = compact_attributes(attributes)
                    if compact:
                        item['attributes'] = compact
                items.append(item)
            return package_status(items)

        async def run_action(action_id):
            await self.scripts[action_id].async_run(context=Context())

        async def run_service(domain, service, data):
            target = data.get('entity_id')
            ids = target if isinstance(target, list) else [target] if target else []
            for entity_id in ids:
                if hass.states.get(entity_id) is None:
                    raise ValueError('unknown_entity')
            await hass.services.async_call(domain, service, data, blocking=True, context=Context())

        self._list_entities = list_entities
        self._run_service = run_service
        self.gateway = Gateway(read_state,run_action,self.policy,catalogs,self.language,
            name_reader=lambda entity:read_attribute(entity,'friendly_name') or entity,
            unit_reader=lambda entity:read_attribute(entity,'unit_of_measurement'),
            authorized=self.principal_active,
            list_reader=list_entities if self.generic_tools else None,
            service_runner=run_service if self.generic_tools else None)

    async def make_scripts(self, policy):
        # Validate device actions and nested conditions with HA before creating any
        # Script objects. Keep the user's JSON configuration in the config entry.
        validated = [(action, await async_validate_actions_config(
            self.hass, cv.SCRIPT_SCHEMA(action.sequence))) for action in policy.actions]
        scripts = {}
        try:
            for action, sequence in validated:
                scripts[action.id] = Script(self.hass,sequence,action.name,DOMAIN,
                                            script_mode='single')
        except Exception:
            await asyncio.gather(*(script.async_unload() for script in scripts.values()))
            raise
        return scripts

    async def stop_actions(self):
        await asyncio.gather(*(script.async_stop() for script in self.scripts.values()))

    def principal_active(self, principal):
        grant = self.authority.grants.get(principal)
        now = self.authority.clock()
        return bool(self.active and self.accepting and grant and grant['access_expires'] > now
                    and grant['refresh_expires'] > now and grant.get('resource') == self.authority.resource)

    async def save(self):
        await self.store.async_save(copy.deepcopy(self.authority.snapshot()))

    async def revoke(self):
        async with self.configuration_lock:
            self.accepting = False
            try:
                async with self.token_lock:
                    self.authority.revoke_access()
                    await self.save()
                await self.stop_actions()
                async with self.gateway.lock:
                    self.gateway.clear()
                emit('admin','revoked',grant_count=0)
            finally:
                self.accepting = self.active

    async def apply_options(self, entry):
        async with self.configuration_lock:
            await self._apply_options(entry)

    async def _apply_options(self, entry):
        settings = entry.options or entry.data
        policy = Policy.from_dict(settings)
        language = choose_language(settings.get('language',self.hass.config.language),self.catalogs)
        # Administrators may opt in to keeping existing grants across policy
        # changes; by default any change revokes access and requires pairing.
        preserve_access = settings.get('preserve_access') is True
        generic_tools = settings.get('generic_tools') is True
        if policy != self.policy:
            scripts = await self.make_scripts(policy)
            # Consent cannot start or finish against the old policy during the
            # awaited persistence/Script cleanup before replacement.
            self.accepting = False
            adopted = False
            try:
                async with self.token_lock:
                    if preserve_access:
                        # A pending consent/code described the old permissions.
                        # Only already-issued grants inherit the updated policy.
                        self.authority.cancel_authorization()
                    else:
                        self.authority.revoke_access()
                    await self.save()
                await asyncio.gather(*(script.async_unload() for script in self.scripts.values()))
                async with self.gateway.lock:
                    self.policy, self.gateway.policy = policy, policy
                    self.scripts = scripts
                    adopted = True
                    self._use_generic(generic_tools)
                    self.gateway.clear()
                    if not preserve_access:
                        emit('admin','revoked',grant_count=0)
            finally:
                if not adopted:
                    await asyncio.gather(*(script.async_unload() for script in scripts.values()))
                self.accepting = self.active
        elif generic_tools != self.generic_tools:
            # Same permission boundary as a policy edit: the consent page disclosed
            # the previous grant. Sessions restart so the client reloads its tools.
            self.accepting = False
            try:
                async with self.token_lock:
                    if preserve_access:
                        self.authority.cancel_authorization()
                    else:
                        self.authority.revoke_access()
                    await self.save()
                async with self.gateway.lock:
                    self._use_generic(generic_tools)
                    self.gateway.clear()
                    if not preserve_access:
                        emit('admin','revoked',grant_count=0)
            finally:
                self.accepting = self.active
        self.language = self.gateway.language = language

    def _use_generic(self, enabled):
        self.generic_tools = enabled is True
        self.gateway.list_reader = self._list_entities if self.generic_tools else None
        self.gateway.service_runner = self._run_service if self.generic_tools else None

    async def stop(self):
        self.active = self.accepting = False
        async with self.configuration_lock:
            await asyncio.gather(*(script.async_unload() for script in self.scripts.values()))
            async with self.gateway.lock:
                self.gateway.clear()

    def pair(self):
        if not self.active or not self.accepting:
            raise ValueError('Connector is not accepting authorization')
        secret = self.authority.pair()
        emit('admin','pair_created',pending_count=len(self.authority.pending),
             clients_count=len(self.authority.clients))
        return secret

    def rate_allowed(self, category, limit, window=60):
        now = time.monotonic()
        bucket = [t for t in self.limits.get(category,[]) if t > now-window]
        self.limits[category] = bucket
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True


async def async_setup(hass, config):
    from .http import register_views
    from .frontend import async_register_editor
    from .oauth_page import load_logo
    logo = await hass.async_add_executor_job(load_logo)
    await async_register_editor(hass)
    register_views(hass, logo=logo)
    return True


async def async_setup_entry(hass, entry):
    catalogs = await hass.async_add_executor_job(load_catalogs)
    store = Store(hass,1,DOMAIN,private=True)
    runtime = Runtime(hass,entry,store,await store.async_load(),catalogs)
    runtime.scripts = await runtime.make_scripts(runtime.policy)
    hass.data[DOMAIN] = runtime
    entry.async_on_unload(entry.add_update_listener(async_update_options))
    emit('setup','loaded',warning=True,version=VERSION,grant_count=len(runtime.authority.grants))
    return True


async def async_update_options(hass, entry):
    if runtime := hass.data.get(DOMAIN):
        await runtime.apply_options(entry)


async def async_unload_entry(hass, entry):
    if runtime := hass.data.get(DOMAIN):
        await runtime.stop()
        hass.data.pop(DOMAIN,None)
    return True


async def async_remove_entry(hass, entry):
    await Store(hass,1,DOMAIN,private=True).async_remove()
