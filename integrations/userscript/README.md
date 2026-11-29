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
| `SELECTOR_NOT_FOUND` | `adapter.ts::assertSelectorsPresent`, `request-manager.ts::submitPrompt/clickSend` |
| `SEND_FAILED` | `request-manager.ts` when writing the prompt or clicking send throws; adapter `failure_states` |
| `GENERATION_TIMEOUT` | `streaming-reader.ts` hard ceiling |
| `SESSION_EXPIRED` | adapter `failure_states` (`.session-expired-banner`, `.login-wall`) |
| `RATE_LIMITED` | adapter `failure_states` |
| `USER_ACTION_REQUIRED` | stop selectors / verification walls — the hard safety boundary |
| `TOOL_CALL_LIMIT` | adapter `failure_states` |
| `UNCERTAIN_SUBMISSION` | page restored mid-request, or socket died mid-request |

Submitting an uncertain request again is never automatic: the owner decides.
