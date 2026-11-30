# Userscript permissions — what the script may touch, and why

> Companion to `docs/SPEC.md` §6 Phase 1.3, which requires every `@match`, `@grant`,
> and `@connect` the bundle declares to be documented here. `tests/test_userscript_bundle.py`
> parses the built bundle's metadata block and fails if this file does not cover every
> entry, so the two cannot drift.

## Metadata in the built bundle

| Directive | Value | Why it is needed |
|---|---|---|
| `@match` | `http://mock.local/*` | The Phase 1 mock provider page (`integrations/mock-provider/`) — the only target every test runs against. |
| `@match` | `http://127.0.0.1:3000/*` | The same mock provider served on the loopback dev port used by the repo's own tooling. |
| `@match` | `http://localhost:3000/*` | Loopback alias for the same page when the dev server is addressed by name. |
| `@grant` | `GM_getValue` | Read the paired bridge URL, device id, device credential, provider, and the adapter document cached from the bridge. |
| `@grant` | `GM_setValue` | Persist the adapter document the bridge serves, so a page load works before the first adapter frame arrives. |
| `@connect` | `127.0.0.1` | The only network peer the script is allowed: the Local Browser Bridge on loopback. |
| `@run-at` | `document-idle` | The adapter selectors can only be resolved after the provider page has rendered. |
| `@noframes` | (flag) | The script must act on the top-level tab the owner is looking at, never inside an embedded frame. |

There is deliberately **no** `@match` for a real provider in this build. Real-provider
adapters may only be scaffolded as disabled files with `not_verified` capabilities and a
README stating the terms-check requirement (SPEC §6 Phase 1.3); none ships enabled.

## What the script reads and writes

- **Reads:** the provider page's DOM through the adapter selectors only — input, send,
  stop, reply container, generating indicator, keep-working/PR buttons, repository
  selector, and the stop selectors. It never reads cookies, `localStorage` keys it does
  not own, passwords, tokens shown on the page, or any browser profile data.
- **Writes:** the prompt text into the adapter's input, then a click on the adapter's
  send control. The agent-mode commands (`docs/PROTOCOL.md` §6.1.2) add three more
  page actions, each of them a click or a selection on a control the adapter declares:
  the keep-working control, the create-PR control, and the provider's own stop
  control; `select_repo` sets the value of the repository select and dispatches a
  `change` event. `new_session` clears the reply container. The script never clicks a
  stop selector (verification, login, terms) — those only cause `USER_ACTION_REQUIRED`.
- **Stores:** `nexus_bridge_url`, `nexus_device_id`, `nexus_device_token`,
  `nexus_provider`, and the adapter YAML last served by the bridge. Prompts and responses
  are never stored.

## What it never does (SPEC §3.1, §3.2)

- No CAPTCHA, login, or challenge interaction: a stop selector being present raises
  `USER_ACTION_REQUIRED` and hands control back to the owner.
- No identity rotation, no anti-bot evasion, no request replay against the provider.
- No remote network peer: the only WebSocket is `ws://127.0.0.1:<port>/ws/bridge`, and a
  non-loopback URL is rejected before a socket is constructed (`security/origin.ts`).
- No prompt or response text in logs: the logger redacts credential-shaped strings and
  describes long text by length and hash only.

## Loopback and origin rules

1. The bridge URL must be `ws://127.0.0.1:<port>/ws/bridge`. `wss:`, any other host,
   `localhost` (which may resolve to `::1`), and any other path are refused.
2. The page origin is sent in the first `HEARTBEAT` frame and must equal the WebSocket
   handshake `Origin` header; the bridge closes with `4403` on a mismatch, and the script
   repeats the comparison on inbound frames.
3. The adapter's `origins` list is a second, page-side allow-list so a script installed
   on the wrong tab does nothing at all.
