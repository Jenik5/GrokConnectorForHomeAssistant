"""Bounded parameter permissions and fixed routing; no real service execution."""
import asyncio
import copy
import json
import unittest
from test_gateway import action, policy, gateway, i18n

SPECS = {'brightness':{'type':'integer','minimum':0,'maximum':100,'default':100},
         'enabled':{'type':'boolean','default':False},
         'mode':{'type':'string','enum':['warm','cool'],'default':'warm'}}

def configured(sequence=None, specs=None):
    return {**action(sequence=sequence or [{'action':'light.turn_on',
        'target':{'entity_id':'light.example'},'data':{'brightness_pct':'{{ brightness }}'}}]),
        'parameters':copy.deepcopy(SPECS if specs is None else specs)}


class ParameterPolicyTests(unittest.TestCase):
    def test_round_trip_empty_compatibility_and_permission_equality(self):
        raw=configured(); parsed=policy.Action.from_dict(raw)
        self.assertEqual(parsed.as_dict(),raw)
        self.assertEqual(parsed.sequence[0]['target'],{'entity_id':'light.example'})
        for empty in (None,'',{}):
            self.assertEqual(policy.Action.from_dict({**action(),'parameters':empty}).as_dict(),action())
        changed=copy.deepcopy(raw);changed['parameters']['brightness']['maximum']=90
        changed['parameters']['brightness']['default']=90
        self.assertNotEqual(parsed,policy.Action.from_dict(changed))

    def test_only_bounded_numbers_booleans_and_enumerated_strings(self):
        invalid=[{'x':{'type':'number'}},{'x':{'type':'integer','minimum':0}},
            {'x':{'type':'number','minimum':True,'maximum':100}},
            {'x':{'type':'number','minimum':0,'maximum':float('inf')}},
            {'x':{'type':'number','minimum':10**1000,'maximum':10**1001}},
            {'x':{'type':'string'}},{'x':{'type':'string','enum':[]}},
            {'x':{'type':'string','enum':['{{ evil }}']}},
            {'x':{'type':'string','enum':['bad\tvalue']}},
            {'x':{'type':'boolean','default':1}},{'x':{'type':'object'}},
            {key:{'type':'boolean'} for key in ('entity_id','service','target','context')},
            {f'p{n}':{'type':'boolean'} for n in range(9)}]
        for specs in invalid:
            with self.subTest(specs=str(specs)[:80]),self.assertRaises(policy.PolicyError):
                policy.Action.from_dict(configured(specs=specs))

    def test_templated_services_targets_and_data_routing_are_rejected_in_nested_blocks(self):
        unsafe=[{'action':'{{ mode }}','target':{'entity_id':'light.example'}},
            {'service_template':'{{ mode }}','entity_id':'light.example'},
            {'service':'light.turn_on','target':{'entity_id':'{{ mode }}'}},
            {'action':'light.turn_on','data':{'entity_id':'{{ mode }}'}},
            {'action':'light.turn_on','data_template':'{{ payload }}'},
            {'action':'light.turn_on','target':{'area_id':'{{ mode }}'}},
            {'sequence':'{{ steps }}'},
            {'action':'script.example','response_variable':'{{ mode }}'}]
        for step in unsafe:
            for sequence in ([step],[{'choose':[{'conditions':[],'sequence':[step]}]}],
                             [{'parallel':[{'sequence':[step]}]}]):
                with self.subTest(sequence=sequence),self.assertRaises(policy.PolicyError):
                    policy.Action.from_dict(configured(sequence))
        # Existing parameter-free actions retain administrator-authored templates.
        self.assertEqual(policy.Action.from_dict(action(sequence=[unsafe[0]])).sequence,[unsafe[0]])

    def test_parameter_payload_size_and_invalid_unicode_are_rejected(self):
        for choices in ([str(n)+'x'*1000 for n in range(32)], [chr(0xd800)]):
            with self.assertRaises(policy.PolicyError):
                policy.Action.from_dict(configured(specs={'mode':{
                    'type':'string','enum':choices,'max_length':1024}}))

    def test_normal_payload_keys_are_not_confused_with_action_blocks(self):
        sequence=[{'action':'script.example','data':{
            'settings':{'default':1,'sequence':'ordinary text','then':False},
            'brightness':'{{ brightness }}'}}]
        self.assertEqual(policy.Action.from_dict(configured(sequence)).sequence,sequence)

    def test_strict_argument_parsing_defaults_and_unknown_field_rejection(self):
        specs=policy.normalize_parameters(SPECS)
        self.assertEqual(policy.parse_arguments(specs,{}),{'brightness':100,'enabled':False,'mode':'warm'})
        valid=policy.parse_arguments(specs,{'brightness':66.0,'enabled':True,'mode':'cool'})
        self.assertEqual(valid,{'brightness':66,'enabled':True,'mode':'cool'})
        for args in ({'brightness':True},{'brightness':'66'},{'brightness':101},
                     {'brightness':66.5},{'brightness':float('nan')}, {'brightness':10**1000},
                     {'mode':'other'},{'mode':'{{ state }}'}, {'enabled':1},
                     {'entity_id':'light.other'}, {'service':'light.turn_off'},[],'value'):
            with self.subTest(args=str(args)[:80]),self.assertRaises(policy.PolicyError):
                policy.parse_arguments(specs,args)
        required=policy.normalize_parameters({'x':{'type':'boolean','required':True}})
        with self.assertRaises(policy.PolicyError):policy.parse_arguments(required,{})


class ParameterGatewayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.runs=[]
        async def run(identifier,variables=None):
            self.runs.append((identifier,copy.deepcopy(variables)))
        self.gateway=gateway.Gateway(lambda _:None,run,
            policy.Policy.from_dict({'actions':[configured()]}),i18n.load_catalogs())
        self.session=self.gateway.open_session('grant')

    async def call(self,request_id=1,args=None,name=None):
        return await self.gateway.rpc({'jsonrpc':'2.0','id':request_id,'method':'tools/call',
            'params':{'name':name or 'action_'+'a'*32,'arguments':{} if args is None else args}},
            'grant',session=self.session)

    async def test_mcp_schema_contains_bounded_fields_and_status_remains_empty(self):
        tools=self.gateway.tools();schema=tools[1]['inputSchema']
        self.assertFalse(schema['additionalProperties'])
        self.assertEqual(schema['properties']['brightness']['maximum'],100)
        self.assertEqual(schema['properties']['mode']['enum'],['warm','cool'])
        self.assertEqual(tools[0]['inputSchema'],gateway.EMPTY_INPUT)
        schema['properties']['mode']['enum'].append('evil')
        self.assertEqual(self.gateway.tools()[1]['inputSchema']['properties']['mode']['enum'],['warm','cool'])

    async def test_retries_normalize_defaults_aliases_numbers_and_reject_different_values(self):
        first=await self.call('retry')
        alias=next(iter(self.gateway.action_tools()))
        self.assertEqual(await self.call('retry',{'brightness':100.0,'enabled':False,'mode':'warm'},alias),first)
        changed=await self.call('retry',{'brightness':66})
        self.assertEqual(changed['error']['code'],-32602)
        self.assertEqual(len(self.runs),1)
        await self.call('new',{'brightness':66})
        self.assertEqual(len(self.runs),2)
        self.assertEqual(self.runs[-1][1]['brightness'],66)

    async def test_concurrent_duplicate_executes_once_and_rejects_bad_fields(self):
        first,second=await asyncio.gather(self.call('same',{'brightness':33}),self.call('same',{'brightness':33}))
        self.assertEqual(first,second);self.assertEqual(len(self.runs),1)
        for args in ({'brightness':101},{'entity_id':'light.other'},{'mode':'invalid'}):
            self.assertIn('error',await self.call('invalid',args))
        self.assertIn('error',await self.call('status',{'brightness':1},'entities_status'))
        self.assertEqual(len(self.runs),1)

    async def test_uncertain_execution_is_cached_with_parameters_without_exception_disclosure(self):
        async def fail(identifier,variables=None):
            self.runs.append(identifier);raise RuntimeError('PRIVATE_VALUE')
        self.gateway.action_runner=fail
        first=await self.call('failure',{'brightness':66})
        self.assertTrue(first['result']['isError'])
        self.assertNotIn('PRIVATE_VALUE',json.dumps(first))
        self.assertEqual(await self.call('failure',{'brightness':66.0}),first)
        self.assertEqual(len(self.runs),1)
