"""Opt-in Bot callback and persistent-registration security regressions."""
import base64
import copy
import hashlib
import json
import unittest
from test_security import security, BASE, CALLBACK

WEB = 'https://www.cursor.com/agents/mcp/oauth/callback'
LOOP = 'http://localhost:8787/callback'


class BotTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.auth = security.OAuthAuthority(BASE, clock=lambda: self.now, grok_bot=True)
        self.verifier = 'v' * 64
        self.challenge = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).decode().rstrip('=')

    def params(self, auth, uri):
        client = auth.register({'redirect_uris': [uri]})['client_id']
        return {'client_id': client, 'redirect_uri': uri, 'response_type': 'code',
            'state': 'test-state', 'resource': auth.resource,
            'code_challenge_method': 'S256', 'code_challenge': self.challenge}

    def exchange_params(self, auth, params):
        transaction = auth.begin(params)
        _, code, _ = auth.approve(transaction, auth.pair())
        return {'grant_type': 'authorization_code', 'code': code, 'client_id': params['client_id'],
                'redirect_uri': params['redirect_uri'], 'resource': auth.resource, 'code_verifier': self.verifier}

    def test_bot_requires_exact_boolean_opt_in_and_callback_match(self):
        for flag in (False, None, 'true', 1):
            auth = security.OAuthAuthority(BASE, grok_bot=flag)
            for uri in security.BOT_CALLBACKS:
                with self.subTest(flag=flag, uri=uri), self.assertRaises(security.OAuthError):
                    auth.register({'redirect_uris': [uri]})
        for uri in security.BOT_CALLBACKS:
            self.assertTrue(self.auth.callback_allowed(uri))
        for uri in (LOOP+'?x=1', LOOP+'#fragment', LOOP+'/',
                    'http://localhost:8788/callback', 'http://127.1:8787/callback',
                    'http://localhost.evil.example:8787/callback', 'http://[::1]:8787/callback',
                    WEB+'?x=1', WEB+'#', WEB.replace('www.cursor.com','evil.cursor.com'),
                    WEB.replace('www.cursor.com','www.cursor.com.evil.example'),
                    WEB.replace('www.cursor.com','user@www.cursor.com'), WEB+'\n',
                    'cursor://anysphere.cursor-mcp/oauth/callback', 'https://www.cursor.com/other'):
            with self.subTest(uri=uri):
                self.assertFalse(self.auth.callback_allowed(uri))

    def test_mixed_registration_returns_only_accepted_uris_and_rejects_empty_or_malformed_lists(self):
        unsupported = 'cursor://anysphere.cursor-mcp/oauth/callback'
        accepted = self.auth.register({'redirect_uris': [unsupported, WEB, LOOP, WEB]})
        self.assertEqual(accepted['redirect_uris'], [WEB, LOOP])
        self.assertEqual(self.auth.clients[accepted['client_id']]['redirects'], [WEB, LOOP])
        # The published metadata also includes the normal Grok callback (five total).
        uris = [*security.BOT_CALLBACKS, CALLBACK]
        self.assertEqual(self.auth.register({'redirect_uris': uris})['redirect_uris'], uris)
        for uris in ([], [unsupported], [WEB, {}], [WEB]*9, ['x'*2049, WEB]):
            with self.subTest(uris=str(uris)[:40]), self.assertRaises(security.OAuthError):
                self.auth.register({'redirect_uris': uris})
        default = security.OAuthAuthority(BASE)
        with self.assertRaises(security.OAuthError):
            default.register({'redirect_uris': [CALLBACK, unsupported]})

    def test_each_callback_requires_pairing_and_completes_pkce_exchange(self):
        for uri in security.BOT_CALLBACKS:
            with self.subTest(uri=uri):
                params = self.params(self.auth, uri)
                transaction = self.auth.begin(params)
                with self.assertRaises(security.OAuthError):
                    self.auth.approve(transaction, 'incorrect')
                redirect, code, _ = self.auth.approve(transaction, self.auth.pair())
                self.assertEqual(redirect, uri)
                tokens = self.auth.token({'grant_type': 'authorization_code', 'code': code,
                    'client_id': params['client_id'], 'redirect_uri': uri,
                    'resource': self.auth.resource, 'code_verifier': self.verifier})
                self.assertIsNotNone(self.auth.authenticate('Bearer '+tokens['access_token']))

    def test_restart_preserves_unapproved_client_until_expiry_but_not_pairing_or_codes(self):
        params = self.params(self.auth, LOOP)
        self.exchange_params(self.auth, params)
        saved = json.loads(json.dumps(self.auth.snapshot()))
        self.assertEqual(set(saved), {'clients', 'grants'})
        restored = security.OAuthAuthority(BASE, saved, clock=lambda:self.now, grok_bot=True)
        self.assertIn(params['client_id'], restored.clients)
        self.assertEqual((restored.pending, restored.codes, restored.pair_hash), ({}, {}, None))
        restored.token(self.exchange_params(restored, params))
        # A separate, unapproved client expires on schedule despite restart.
        expiring = self.params(self.auth, WEB)
        self.now += 3601
        expired = security.OAuthAuthority(BASE, self.auth.snapshot(), clock=lambda:self.now, grok_bot=True)
        with self.assertRaises(security.OAuthError):
            expired.begin(expiring)
        self.assertEqual(security.OAuthAuthority(BASE).snapshot()['clients'], {})

    def test_cursor_csp_bridge_does_not_become_a_registered_oauth_callback(self):
        for uri in ('https://cursor.com/agents/mcp/oauth/callback',
                    'https://cursor.com/bot/mcp/oauth/callback',
                    'grokbot://oauth/callback'):
            with self.subTest(uri=uri):
                self.assertFalse(self.auth.callback_allowed(uri))
                with self.assertRaises(security.OAuthError):
                    self.auth.register({'redirect_uris':[uri]})

    def test_client_cap_survives_restart_and_expiry_frees_capacity(self):
        for _ in range(64):
            self.auth.register({'redirect_uris':[WEB]})
        restored = security.OAuthAuthority(BASE, self.auth.snapshot(), clock=lambda:self.now, grok_bot=True)
        with self.assertRaises(security.OAuthError):
            restored.register({'redirect_uris':[WEB]})
        self.now += 3601
        restored.register({'redirect_uris':[WEB]})
        self.assertEqual(len(restored.clients), 1)

    def test_disabling_and_loading_disabled_revoke_only_bot_grants(self):
        bot = self.params(self.auth, LOOP)
        normal = self.params(self.auth, CALLBACK)
        bot_tokens = self.auth.token(self.exchange_params(self.auth, bot))
        normal_tokens = self.auth.token(self.exchange_params(self.auth, normal))
        saved = self.auth.snapshot()
        self.auth.begin(bot)
        self.auth.set_grok_bot(False)
        for auth in (self.auth, security.OAuthAuthority(BASE, saved, clock=lambda:self.now)):
            self.assertNotIn(bot['client_id'], auth.clients)
            self.assertIsNone(auth.authenticate('Bearer '+bot_tokens['access_token']))
            self.assertIsNotNone(auth.authenticate('Bearer '+normal_tokens['access_token']))
            self.assertEqual((auth.pending, auth.codes), ({}, {}))
            with self.assertRaises(security.OAuthError):
                auth.token({'grant_type':'refresh_token', 'client_id':bot['client_id'],
                    'refresh_token':bot_tokens['refresh_token'], 'resource':auth.resource})
            refreshed = auth.token({'grant_type':'refresh_token', 'client_id':normal['client_id'],
                'refresh_token':normal_tokens['refresh_token'], 'resource':auth.resource})
            self.assertIsNotNone(auth.authenticate('Bearer '+refreshed['access_token']))

    def test_pkce_resource_and_exact_registered_redirect_remain_mandatory(self):
        params = self.params(self.auth, LOOP)
        for change in ({'code_challenge_method':'plain'}, {'resource':BASE+'/wrong'},
                       {'redirect_uri':WEB}):
            with self.subTest(change=change), self.assertRaises(security.OAuthError):
                self.auth.begin({**params, **change})
        for change in ({'code_verifier':'x'*64}, {'redirect_uri':WEB}, {'resource':BASE+'/wrong'}):
            exchange = self.exchange_params(self.auth, params)
            with self.subTest(change=change), self.assertRaises(security.OAuthError):
                self.auth.token({**exchange, **change})
