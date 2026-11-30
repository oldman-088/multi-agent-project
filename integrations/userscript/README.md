# NEXUS userscript — Local Browser Bridge client

Declarative-adapter userscript for the NEXUS Local Browser Bridge. It submits prompts
through the **visible UI** of a provider tab, streams the reply back, and never touches
cookies, credentials, or verification screens (`docs/SPEC.md` §3.1, §3.2, §6 Phase 1.3).

```
src/
  main.ts                 entry point: wires storage, adapter, client, supervisor, handler
  core/
    bridge-client.ts      the only WebSocket: loopback-only, validated frames, close codes
    message-handler.ts    dispatches validated frames, serialises outbound frames
    request-manager.ts    submission, idempotency, typed errors, normalised responses
    agent-commands.ts     agent-mode commands (keep working, create PR, stop, …)
    streaming-reader.ts   MutationObserver deltas + completion/timeout rules
    connection.ts         heartbeat + exponential backoff + fatal close handling
    heartbeat.ts          ACK liveness supervision
    backoff.ts            full-jitter exponential backoff
    normalizer.ts         NormalizedBridgeResponse shape (usage always null)
    page-state.ts         AgentPageState reporting
    adapter.ts            adapter schema validation + selector test
    yaml.ts               dependency-free YAML subset parser
    dom.ts                "present" vs "visible" helpers
    logger.ts             redacting logger
  security/
    origin.ts             loopback URL + page-origin policy
    schema.ts             inbound frame validation and length bounds
  build.mjs               dependency-free bundler (uses the project's `typescript`)
adapters/                 declarative provider adapters (mock.yaml, generic.yaml)
schemas/adapter.schema.json   mirror of the bridge's ADAPTER_JSON_SCHEMA
tests/                    jsdom suite (vitest)
```

## Build

```bash
npm run build:userscript     # writes dist/nexus.user.js (git-ignored build artifact)
npm run typecheck:userscript
npm run test:userscript
```

`dist/` is generated, never committed. The build embeds `adapters/*.yaml` verbatim so a
freshly installed script works before it has fetched anything from the bridge.

### The `failure_states` extension

The bridge's adapter schema allows extra keys inside `capabilities`, and the mock
adapter uses that to ship the typed-error mapping with the data instead of
hard-coding it in the script: each rule maps a CSS selector that is present on the
page to one of the eight typed errors and, optionally, to a page state.

```yaml
capabilities:
  failure_states:
    - selector: ".terms-prompt"
      error: USER_ACTION_REQUIRED
      page_state: needs_human
```

`request-manager.ts::detectFailureState` checks these rules before it touches the
page, so a page that shows one of them is refused rather than acted on. The
`mock` adapter's rules cover the seven failure modes the mock provider can present
plus the three stop screens the specification names (CAPTCHA challenge, login wall,
terms prompt); `tests/mock-provider.test.ts` asserts that no rule is dead — every
selector has to match an element the provider can actually show.

## Install (development)

1. Install Tampermonkey (or Violentmonkey) in the browser profile the owner will use.
2. Open `dist/nexus.user.js` and install it.
3. Pair the browser through the Connection Manager wizard, which stores
   `nexus_device_id` / `nexus_device_token` / `nexus_bridge_url` for the script.
4. Start the bridge: `python -m integrations.browser_bridge.src.app`.
5. Open the provider tab (`http://mock.local/` in development — see
   `integrations/mock-provider/`).

Nothing in this build is verified against a real third-party provider. Any real-provider
adapter must ship disabled with `not_verified` capabilities and a README recording the
terms check (`docs/ADAPTERS.md` §4).

## Manual verification performed in this task

The suite runs in jsdom against the real mock-provider markup
(`integrations/mock-provider/index.html`), which is the strongest check available
without a browser in the build sandbox. Installing the built bundle in a real
Tampermonkey profile is **not** verified in this task and must be done by hand before
this slice is called production-ready; see `docs/IMPLEMENTATION_STATUS.md` and
`docs/DEVELOPMENT_LOG.md` for the recorded limitation.

## Error states

| Code | Where it is produced |
|---|---|
| `SELECTOR_NOT_FOUND` | `adapter.ts::assertSelectorsPresent`, `request-manager.ts::submitPrompt/clickSend`, `agent-commands.ts::require` |
| `SEND_FAILED` | `request-manager.ts` when writing the prompt or clicking send throws; adapter `failure_states`; `agent-commands.ts` when a control throws or an argument is unusable |
| `GENERATION_TIMEOUT` | `streaming-reader.ts` hard ceiling |
| `SESSION_EXPIRED` | adapter `failure_states` (`.session-expired-banner`, `.login-wall`) |
| `RATE_LIMITED` | adapter `failure_states` |
| `USER_ACTION_REQUIRED` | adapter `failure_states` (`.captcha-challenge`, `.manual-verification-wall`, `.terms-prompt`) and the stop selectors — the hard safety boundary |
| `TOOL_CALL_LIMIT` | adapter `failure_states` |
| `UNCERTAIN_SUBMISSION` | page restored mid-request, or socket died mid-request |

`UNSUPPORTED_COMMAND` is not one of the eight operational errors: it means the bridge
asked for something this provider cannot do (an agent-mode command against an adapter
that declares no agent mode), so it is reported in the command result rather than as a
request failure.

Submitting an uncertain request again is never automatic: the owner decides.

## Agent-mode commands

The bridge drives a provider tab through the nine agent-mode commands
(`docs/PROTOCOL.md` §5 and §6.1.2). `src/core/agent-commands.ts` executes them
through the adapter's declared selectors and the page's **visible** UI only:

| Command | What the page is asked to do |
|---|---|
| `new_session` | Clear the last reply. |
| `submit` | Write a prompt and send it (through the request manager, so idempotency and the normal `RESPONSE` path apply). |
| `keep_working` | Click the provider's "keep working" control. |
| `stop` | Click the provider's stop control and cancel the in-flight request once. |
| `read_last_reply` | Read the reply container. |
| `selector_test` | Report, per adapter selector, whether it is still present and visible. |
| `select_repo` | Choose the repository in the page's own select control. |
| `create_pr` | Click the provider's "create PR" control and return the published URL. |
| `close_feedback` | Stop waiting for output and report the page state. |

The read-only commands (`read_last_reply`, `selector_test`) and `stop` stay
available while the page waits for a human — the same split the bridge applies in
`integrations/browser_bridge/protocol.py`. Every other command is refused with
`USER_ACTION_REQUIRED` and a `VERIFICATION_REQUIRED` frame while a verification,
login, or terms wall is on screen: the script never interacts with one.

`keep_working`, `select_repo` and `create_pr` need the provider's agent-mode UI, so
they are refused with `UNSUPPORTED_COMMAND` when the adapter declares
`capabilities.agent_mode` as anything but `supported` — the `generic` adapter does
exactly that, so the script reports "this provider has no agent mode" instead of a
confusing missing-selector error.

