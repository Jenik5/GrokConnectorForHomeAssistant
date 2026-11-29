# Scoped OAuth compatibility review — 2026-11-29

Release 2026.11.29.1 combines administrator-selected script response output and
opt-in Cursor/Grok Bot OAuth callbacks. It does not introduce generic tools,
whole-house enumeration, caller-selected entities/services, or new MCP arguments.

## OAuth boundary

- The new mode requires an exact Boolean administrator setting; upgrades default
  to the existing Grok-only callback policy. Four exact URIs are added, verified
  against https://cursor.com/oauth/mcp-client.json on 2026-11-29. There is no
  runtime metadata fetch, wildcard Cursor host or arbitrary loopback port/path.
- The callback allowlist establishes eligibility, not proof of client identity.
  Pairing-secret approval, PKCE S256, exact redirect matching, resource binding,
  transaction cookies and refresh replay protection remain the authority checks.
- Only in Bot mode, a bounded mixed DCR list returns its accepted subset. An
  empty eligible list fails. Custom schemes and other addresses are not stored,
  redirected to, put into CSP, or logged. Normal mode retains strict rejection.
- CSP uses HTTP only for the two exact loopback callbacks. Public HA and its
  transaction cookie remain HTTPS/secure. No broader CORS origins are added.
- Unapproved registrations are persisted only in Bot mode, retain one-hour TTL,
  64-client cap and registration rate limits, and grant no access before approval.
  Storage failure rolls back the new in-memory registration. Neither pending
  consent nor pairing/authorization codes are persisted.
- Disabling removes Bot registrations and their grants, including refresh access,
  cancels unfinished pairing and resets sessions. Ordinary Grok access survives.

## Script output boundary

Only explicit stop output or configured service response variables in HA's final
scope are returned. JSON objects use both structured content and JSON text, with
a 64 KiB strict JSON limit; internal variables and traces are not exported.
Cached errors/success replies retain existing session retry protection. Output
data and credentials are excluded from diagnostics. The administrator controls
what their configured script returns, including any sensor values it reads.

## Validation limits

Regression tests use HA/aiohttp adapters and simulated service execution. They
cover all four callback exchanges through HTTP handlers, pairing/PKCE/resource
checks, callback near-misses, subset registration, restart/expiry/capacity,
storage rollback, option transitions, ordinary-grant preservation, Bot access
and refresh revocation, and credential-free diagnostic capture. They do not
demonstrate live Grok Bot, Tesla, Tailscale or physical-device behavior.
