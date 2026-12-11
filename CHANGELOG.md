# Changelog

## Unreleased

## 2026.12.11.2 — 2026-12-11

- Add administrator-declared bounded parameters for individual named actions ([issue #17](https://github.com/Jenik5/GrokConnectorForHomeAssistant/issues/17), based on meli-san's proposal). Support numbers/integers with explicit minimum/maximum, booleans and text chosen from an administrator-defined enum; at most eight parameters and 16 KiB of declarations per action.
- Advertise parameter schemas to Grok, strictly validate values and pass only declared values/defaults as HA script variables. Existing actions and `entities_status` still reject nonempty arguments unless parameters were explicitly declared for that action.
- Require fixed routing in parameterized sequences: reject templated services, targets, response-variable names, action lists, routing fields in data and whole-data templates, including nested blocks and legacy `service_template`.
- Bind cached request replies to the stable action plus normalized argument values. Equivalent defaults/aliases reuse the reply; conflicting values under the same request ID are rejected without another execution.
- Add native optional Parameters fields and validation errors in all nine languages, examples and security documentation. Parameter changes follow existing permission-change/revocation rules. No whole-house or generic tools are introduced.

## 2026.12.11.1 — 2026-12-11

- Fix [issue #16](https://github.com/Jenik5/GrokConnectorForHomeAssistant/issues/16): allow the verified HTTPS redirect from Cursor's registered `www.cursor.com` callback to `cursor.com` in the pairing page's CSP. This exception applies only to Cursor web callbacks with Grok Bot mode enabled.
- Preserve the exact OAuth redirect URI allowlist, PKCE/resource/cookie checks, existing grants and selected entity/action permissions. Other forms keep their existing destinations; no custom URL schemes or extra loopback destinations are added.
- Add three regressions for the served form CSP, unaffected forms and rejection of the CSP bridge origin as an OAuth redirect URI. Action parameters requested in #17 are not included.

## 2026.11.29.1 — 2026-11-29

- Add optional Grok Bot OAuth compatibility ([issue #14](https://github.com/Jenik5/GrokConnectorForHomeAssistant/issues/14)), off by default. Configure → Grok Bot enables four exact Cursor web/loopback callbacks. Unsupported redirect URIs are omitted from mixed registration lists only in this mode; an empty accepted list is rejected.
- Persist bounded, unapproved registrations in Bot mode until their existing one-hour expiry so an HA restart does not discard the client ID. Pending consent, pairing codes and authorization codes remain memory-only.
- Permit HTTP in pairing-page CSP only for the two exact opted-in loopback callbacks. Keep resource, redirect, PKCE and cookie checks unchanged. Disabling Bot support revokes Bot registrations/grants, cancels unfinished pairing and resets MCP sessions; ordinary Grok grants remain valid.
- Translate the new option into all nine supported languages. Entity/action permissions remain explicitly selected; no whole-house or generic entity tools are added.

- Return configured Home Assistant action/script response data to Grok ([issue #12](https://github.com/Jenik5/GrokConnectorForHomeAssistant/issues/12)). Prefer an explicit script `stop` response; otherwise return visible variables explicitly named by service-call `response_variable` fields.
- Preserve the existing completion response for actions without response data. Multiple response variables retain their names instead of silently selecting the first.
- Return JSON objects as MCP structured content and JSON text, with a 64 KiB strict-JSON output limit. Invalid output produces a private, cached error without automatically rerunning the action. Other script variables and traces are not exported.

## 2026.11.13.1 — 2026-11-13

- Fix [issue #10](https://github.com/Jenik5/GrokConnectorForHomeAssistant/issues/10): load the packaged pairing-page SVG once in Home Assistant's executor during startup instead of reading it on the event loop at import time.
- Render the same inline SVG from memory, with the existing pairing flow and Content Security Policy unchanged.

## 2026.10.25.1 — 2026-10-25

- Add Catalan, French, Italian and Spanish translations of the HA configuration screens, the authorization page and the MCP descriptions.
- Add an opt-in **Keep access after changes** option (Configure menu, all supported languages). When enabled, changing the selected entities or actions keeps existing OAuth grants; active MCP sessions still restart so Grok reloads its tool list. The default is unchanged: any such change revokes access.
- Invalidate unfinished authorizations, unredeemed authorization codes and unused pairing codes on policy changes, including when already-issued grants are preserved.
- Accept refresh requests that omit `resource` only when the existing grant is bound to the unchanged connector resource and matching client ID.
- Reject renewal of stored grants after an origin change, including requests explicitly naming the new origin.
- Include `error="invalid_token"` in rejected Bearer-token challenges while preserving initial OAuth discovery metadata.
- Add private Boolean refresh diagnostics and timed renewal/security regressions. The actual client failure in issue #6 still needs logs or live confirmation.

Updating with the same configured origin and permissions preserves existing configuration and OAuth grants. **Keep access after changes** is off by default; enable it explicitly to let existing pairings inherit added entities/actions without re-pairing. Removed items become unavailable and clients must initialize a new MCP session after permission changes. Explicit revocation always invalidates access.

Validation: 111 Python tests, 5 JavaScript tests, package and syntax checks passed, including nine complete translation pairs. Publication requires successful HACS/hassfest and test CI on the exact release commit. No live HA/Grok/Tesla acceptance test was performed for this release. The specific client failure in issue #6 remains unconfirmed pending reporter-side evidence.

## 2026.10.6.1 — 2026-10-06

- Restyle the OAuth pairing page with the connector logo, a responsive card and automatic light/dark themes.
- Permit only the exact static stylesheet using a SHA-256 CSP hash; scripts and external assets remain blocked.
- Preserve all five languages, HTML escaping, count-only anonymous disclosure and the existing pairing flow.
- Add regressions that independently hash the served stylesheet in every language and check the inline logo for active content or external references.

Updating preserves configured permissions and OAuth grants. This release passed 91 Python tests, 5 JavaScript tests and package checks. See the [focused security review](docs/SECURITY-ASSESSMENT-2026-10-06.md); no live HA deployment or Grok/Tesla acceptance test was performed by the maintainer for this release.

## 2026.10.5.2 — 2026-10-05

- Expose action tools with readable ASCII names derived from their configured names, such as `otevrit_branu`, while retaining their original titles and descriptions.
- Keep legacy `action_<id>` calls compatible with cached client tool lists.
- Prevent collisions with the status tool, legacy identifiers, literal names and generated suffixes; every configured action remains available.
- Bind retry results to the stable action ID, so switching between readable and legacy aliases cannot execute the same request twice.
- Keep fixed empty tool arguments, OAuth permissions and private diagnostic categories unchanged.

Updating with the same configured origin and permissions preserves configuration and OAuth grants. Clients with cached tool lists may display old names until their tool list is refreshed. Renaming a configured action still revokes access and requires new pairing. This release passed 89 Python tests, 5 JavaScript tests and package checks; live client/display behavior needs separate acceptance testing.

## 2026.10.5.1 — 2026-10-05

- Support public HTTPS addresses beyond Nabu Casa: your own domain or reverse proxy, including nonstandard ports.
- Preserve independent OAuth permissions, exact Origin/resource/port binding and existing Nabu Casa grants.
- Reject ambiguous URLs, embedded control characters, credentials, invalid ports and browser IPv4 representations.
- Document valid TLS, proxy setup and the security assessment; update all five language guides.
- Update GitHub Actions checkout and Python setup to v7.

Configure an origin such as `https://ha.example.org:8125`; the MCP URL is that origin followed by `/api/grok_connector/mcp`. The public endpoint needs a valid TLS certificate and must be reachable by Grok. Changing the configured origin requires fresh pairing. An update using the same origin preserves configuration and OAuth grants. Custom proxy/Grok live acceptance remains deployment-specific.

## 2026.10.4.1 — 2026-10-04

First stable release, based on the accepted 0.1.0b7 implementation.

- HACS installation with independent OAuth credentials over Nabu Casa.
- Selection of arbitrary Home Assistant entities for reading.
- Named actions using HA's native editor, including scripts, automations,
  scenes and sequences with user-defined conditions.
- Consistent entity/action lists, optional action icons, immediate icon refresh,
  scrolling for long lists and automatic completion after successful saves.
- English, Czech, German, Polish and Slovak interfaces with extensible locales.
- MCP session-scoped request IDs and bounded duplicate-action reply caching.
- Diagnostic version filtering accepts the date-based stable version format.

The beta series passed HACS installation and Grok web acceptance; the user
confirmed light-on and light-off commands. Tesla client acceptance remains
separate. Updating the release version preserves configured permissions and
OAuth grants.
