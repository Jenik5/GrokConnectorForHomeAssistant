# Grok Bot OAuth compatibility

Enable **Configure → Grok Bot** for Cursor-based Grok Bot clients. This option
defaults to off, including after an upgrade. It changes eligible OAuth clients,
not which Home Assistant entities or actions are exposed. Named actions retain
fixed administrator-authored sequences with empty MCP arguments.

## Eligible callbacks

Only these additional complete URIs are accepted in Bot mode:

- `https://www.cursor.com/agents/mcp/oauth/callback`
- `https://www.cursor.com/bot/mcp/oauth/callback`
- `http://localhost:8787/callback`
- `http://127.0.0.1:8787/callback`

Other ports, paths, subdomains, queries, fragments and custom `cursor://` URIs
are not added. The existing Grok HTTPS callback rules remain available. These
addresses were verified against [Cursor's published client metadata](https://cursor.com/oauth/mcp-client.json)
and [MCP documentation](https://prod.cursor.com/docs/mcp) on 2026-11-29.

In Bot mode a mixed registration list is filtered to eligible URIs, and the
registration response returns exactly that accepted list. If none are eligible,
registration fails. Authorization and token exchange must still use the exact
registered redirect URI. PKCE S256, audience/resource validation, the one-time
pairing code and transaction cookie remain required. Pairing-page CSP permits
the actual HTTP origin only for the two exact loopback callbacks above.
For the two registered Cursor web callbacks, the form CSP also permits
`https://cursor.com`, because Cursor redirects its `www` host to that canonical
host. This is a form-navigation permission only: the apex URL is not accepted as
a new OAuth redirect URI. Other forms, custom schemes and loopback destinations
are not broadened by this exception.

## Restart, expiry and disabling

Bot mode persists unapproved client registrations, with the existing 64-client
cap and one-hour expiry. It does not persist unfinished authorization requests,
pairing codes or authorization codes. After restarting HA, start a fresh pairing
attempt; the previously registered client ID remains usable until it expires.
Expired registrations require a new client registration. Approved clients retain
the existing credential and refresh lifetime rules.

Changing this option cancels unfinished authorization and resets MCP sessions.
Disabling removes registrations containing Bot-only callbacks and revokes their
access/refresh grants, even with **Keep access after changes** enabled. Ordinary
Grok registrations/grants remain available. Stopping active action sequences is
part of the option change; physical effects already performed cannot be undone.

## Network reachability

The configured HA address remains HTTPS with a valid hostname/certificate. The
Grok client and its discovery/registration backend must be able to reach it.
Nabu Casa and other external HTTPS routes work as before. A Tailscale setup may
work if all client components have the required route, but this integration does
not establish a VPN or change network access. The loopback callback refers to
the device running the browser/client, not the HA server.

The reporter's patched setup is evidence for their configuration. This release's
automated tests do not constitute maintainer live Grok Bot/Tesla/Tailscale acceptance.
