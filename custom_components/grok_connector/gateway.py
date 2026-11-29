"""Generic MCP tools for selected state and fixed, administrator-authored actions."""
import asyncio
import copy
import json
import re
import secrets
import time
import unicodedata
from .const import VERSION
from .generic import GENERIC_TOOL_NAMES, STATUS_SCHEMA, parse_status_arguments, resolve, tool_definitions
from .i18n import text

PROTOCOLS = ('2024-11-05','2025-03-26','2025-06-18','2025-11-25')
EMPTY_INPUT = {'type':'object','properties':{},'additionalProperties':False}
SESSION_LIFETIME = 1800
MAX_SESSIONS = 128

def tool_slug(name):
    ascii_name = unicodedata.normalize('NFKD',name).encode('ascii','ignore').decode()
    return re.sub(r'[^a-z0-9]+','_',ascii_name.lower()).strip('_')[:48]

def content(data,error=False):
    return {'content':[{'type':'text','text':json.dumps(data,ensure_ascii=False)}],'isError':error}

class Gateway:
    def __init__(self,state_reader,action_runner,policy,catalogs,language='en',
                 *,name_reader=None,unit_reader=None,authorized=None,clock=time.monotonic,
                 list_reader=None,service_runner=None):
        self.state_reader,self.action_runner,self.policy = state_reader,action_runner,policy
        self.catalogs,self.language,self.clock = catalogs,language,clock
        self.name_reader = name_reader or (lambda entity:entity)
        self.unit_reader = unit_reader or (lambda entity:None)
        self.authorized = authorized or (lambda principal:True)
        self.list_reader,self.service_runner = list_reader,service_runner
        self.lock,self.replies,self.sessions = asyncio.Lock(),{},{}

    def close_session(self, session):
        self.sessions.pop(session, None)
        self.replies = {key:value for key,value in self.replies.items() if key[1] != session}

    def prune_sessions(self):
        now = self.clock()
        for session, (principal, expires) in list(self.sessions.items()):
            if expires <= now or not self.authorized(principal):
                self.close_session(session)

    def open_session(self, principal):
        self.prune_sessions()
        if not self.authorized(principal):
            raise ValueError('Authorization revoked')
        if len(self.sessions) >= MAX_SESSIONS:
            self.close_session(next(iter(self.sessions)))
        session = secrets.token_urlsafe(32)
        self.sessions[session] = (principal, self.clock()+SESSION_LIFETIME)
        return session

    def session_active(self, session, principal):
        self.prune_sessions()
        if not isinstance(session, str) or session not in self.sessions:
            return False
        owner, _ = self.sessions[session]
        if owner != principal:
            return False
        self.sessions[session] = (owner, self.clock()+SESSION_LIFETIME)
        return True

    def clear(self):
        self.replies.clear()
        self.sessions.clear()

    def generic_enabled(self):
        return self.service_runner is not None

    def status_filtered(self):
        return self.list_reader is not None or self.generic_enabled()

    def generic_tool_names(self):
        return GENERIC_TOOL_NAMES if self.generic_enabled() else frozenset()

    def reserved_tool_names(self):
        names = {'entities_status'}
        names.update(self.generic_tool_names())
        return names

    def _selected_status(self, wanted=None, domain=None):
        entities = []
        for entity in self.policy.readable:
            if wanted is not None and entity not in wanted:
                continue
            if domain and entity.split('.',1)[0] != domain:
                continue
            state = self.state_reader(entity)
            item = {'entity_id':entity,'name':str(self.name_reader(entity))[:255],
                    'state':state if isinstance(state,str) else 'unavailable'}
            unit = self.unit_reader(entity)
            if isinstance(unit,str):
                item['unit'] = unit[:64]
            entities.append(item)
        return {'entities':entities}

    def status(self, arguments=None):
        arguments = arguments or {}
        if self.list_reader is not None:
            entity_ids, domain = parse_status_arguments(arguments) if arguments else (None, None)
            listed = self.list_reader(entity_ids, domain)
            return listed if isinstance(listed, dict) else {'entities': listed}
        if arguments:
            entity_ids, domain = parse_status_arguments(arguments)
            return self._selected_status(set(entity_ids) if entity_ids else None, domain)
        return self._selected_status()

    def action_tools(self):
        """Readable names never shadow a status tool, literal slug or legacy alias."""
        slugs = [tool_slug(action.name) for action in self.policy.actions]
        literal_names = set(slugs)
        names = {*self.reserved_tool_names(), *('action_'+action.id for action in self.policy.actions)}
        result = {}
        for action,name in zip(self.policy.actions,slugs):
            if not name or name in names or re.fullmatch(r'action_[a-f0-9]{32}',name):
                stem = (name or 'action')+'_'+action.id[:6]
                name,index = stem,2
                while (name in names or name in literal_names
                       or re.fullmatch(r'action_[a-f0-9]{32}',name)):
                    name,index = stem+'_'+str(index),index+1
            names.add(name)
            result[name] = action
        return result

    def tools(self):
        filtered = self.status_filtered()
        description = text(self.catalogs,self.language,'tool_status_generic' if filtered else 'tool_status')
        schema = STATUS_SCHEMA if filtered else EMPTY_INPUT
        tools = [{'name':'entities_status','description':description,
                  'inputSchema':copy.deepcopy(schema),
                  'annotations':{'readOnlyHint':True,'destructiveHint':False,'idempotentHint':True,'openWorldHint':False}}]
        if self.generic_enabled():
            tools.extend(copy.deepcopy(tool_definitions()))
        for name,action in self.action_tools().items():
            tools.append({'name':name,
                'title':action.name,
                'description':text(self.catalogs,self.language,'tool_action').format(name=action.name,description=action.description),
                'inputSchema':copy.deepcopy(EMPTY_INPUT),
                'annotations':{'readOnlyHint':False,'destructiveHint':True,'idempotentHint':False,'openWorldHint':True}})
        return tools

    async def rpc(self,message,principal,*,session=None):
        if (not isinstance(message,dict) or message.get('jsonrpc') != '2.0'
                or not isinstance(message.get('method'),str)
                or ('id' in message and type(message['id']) not in (str,int))):
            return self.error(None,-32600,'Invalid JSON-RPC request')
        if 'id' not in message:
            return None
        request_id,method = message['id'],message['method']
        params = message.get('params',{})
        if not isinstance(params,dict):
            return self.error(request_id,-32602,'Invalid parameters')
        if not self.authorized(principal):
            return self.error(request_id,-32001,'Authorization revoked')
        if session is not None and not self.session_active(session,principal):
            return self.error(request_id,-32000,'MCP session expired')
        if method == 'initialize':
            requested = params.get('protocolVersion')
            instructions = text(self.catalogs,self.language,'instructions')
            if self.generic_enabled():
                instructions += ' ' + text(self.catalogs,self.language,'instructions_generic')
            result = {'protocolVersion':requested if requested in PROTOCOLS else PROTOCOLS[-1],
                'capabilities':{'tools':{'listChanged':False}},
                'serverInfo':{'name':'Grok Connector','version':VERSION},
                'instructions':instructions}
        elif method == 'ping':
            result = {}
        elif method == 'tools/list':
            result = {'tools':self.tools()}
        elif method == 'tools/call':
            name,arguments = params.get('name'),params.get('arguments',{})
            if set(params)-{'name','arguments','_meta'} or not isinstance(name,str) or not isinstance(arguments,dict):
                return self.error(request_id,-32602,'Invalid tool parameters')
            if name == 'entities_status':
                if arguments and not self.status_filtered():
                    return self.error(request_id,-32602,'Invalid tool parameters')
                try:
                    result = content(self.status(arguments))
                except ValueError:
                    return self.error(request_id,-32602,'Invalid tool parameters')
            elif self.generic_enabled() and name in GENERIC_TOOL_NAMES:
                return await self._run_generic(name,arguments,request_id,principal,session)
            else:
                if arguments != {}:
                    return self.error(request_id,-32602,'Invalid tool parameters')
                async with self.lock:
                    if not self.authorized(principal):
                        return self.error(request_id,-32001,'Authorization revoked')
                    if session is not None and not self.session_active(session,principal):
                        return self.error(request_id,-32000,'MCP session expired')
                    actions = {'action_'+action.id:action for action in self.policy.actions}
                    actions.update(self.action_tools())
                    if name not in actions:
                        return self.error(request_id,-32602,'Action not permitted')
                    action_id = actions[name].id
                    now = self.clock()
                    self.replies = {key:value for key,value in self.replies.items() if value[0] > now}
                    # JSON-RPC IDs identify requests within an MCP session, not
                    # across an OAuth grant. Stateless requests have no reliable
                    # retry identity and must not share a grant-wide cache.
                    key = (principal,session,type(request_id),request_id)
                    if session is not None and key in self.replies:
                        _,previous,cached = self.replies[key]
                        if previous != action_id:
                            return self.error(request_id,-32602,'Request ID already used for another action')
                        result = copy.deepcopy(cached)
                    else:
                        try:
                            await self.action_runner(action_id)
                        except Exception:
                            result = content({'error':'action_execution_uncertain',
                                'instruction':'Do not retry automatically. Check the state and HA trace.'},True)
                        else:
                            result = content({'result':'action_sequence_finished','physical_effect_confirmed':False})
                        if session is not None and session in self.sessions:
                            if len(self.replies) >= 256:
                                self.replies.pop(next(iter(self.replies)))
                            # Both the readable name and legacy alias identify this action.
                            self.replies[key] = (self.clock()+120,action_id,copy.deepcopy(result))
        else:
            return self.error(request_id,-32601,'Method not found')
        return {'jsonrpc':'2.0','id':request_id,'result':result}

    async def _run_generic(self,name,arguments,request_id,principal,session):
        try:
            domain,service,data = resolve(name,arguments)
        except ValueError:
            return self.error(request_id,-32602,'Invalid tool parameters')
        action_id = 'generic:'+name
        async with self.lock:
            if not self.authorized(principal):
                return self.error(request_id,-32001,'Authorization revoked')
            if session is not None and not self.session_active(session,principal):
                return self.error(request_id,-32000,'MCP session expired')
            now = self.clock()
            self.replies = {key:value for key,value in self.replies.items() if value[0] > now}
            key = (principal,session,type(request_id),request_id)
            if session is not None and key in self.replies:
                _,previous,cached = self.replies[key]
                if previous != action_id:
                    return self.error(request_id,-32602,'Request ID already used for another action')
                return {'jsonrpc':'2.0','id':request_id,'result':copy.deepcopy(cached)}
            try:
                await self.service_runner(domain,service,data)
            except ValueError as err:
                # Raised only before the service call, when the entity is absent.
                if err.args == ('unknown_entity',):
                    return self.error(request_id,-32602,'Invalid tool parameters')
                result = content({'error':'action_execution_uncertain',
                    'instruction':'Do not retry automatically. Check the state and HA trace.'},True)
            except Exception:
                result = content({'error':'action_execution_uncertain',
                    'instruction':'Do not retry automatically. Check the state and HA trace.'},True)
            else:
                result = content({'result':'action_sequence_finished','physical_effect_confirmed':False,
                                  'service':domain+'.'+service})
            if session is not None and session in self.sessions:
                if len(self.replies) >= 256:
                    self.replies.pop(next(iter(self.replies)))
                self.replies[key] = (self.clock()+120,action_id,copy.deepcopy(result))
            return {'jsonrpc':'2.0','id':request_id,'result':result}

    @staticmethod
    def error(request_id,code,message):
        return {'jsonrpc':'2.0','id':request_id,'error':{'code':code,'message':message}}
