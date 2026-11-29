# Mock provider page

A static chat/agent-mode page with the exact selectors the userscript's `mock` adapter
declares (`integrations/userscript/adapters/mock.yaml`). It exists so the userscript and
the bridge can be exercised end to end without a real third-party account
(`docs/SPEC.md` §6 Phase 1.2).

## Run it

```bash
# any static file server works; loopback only, like the bridge
python3 -m http.server 3000 --bind 127.0.0.1 --directory integrations/mock-provider
# → http://127.0.0.1:3000/index.html
```

`http://127.0.0.1:3000` is already in the bridge's default origin allow-list and in the
`mock` adapter's `origins`, so no configuration is needed for local development.

## Selectors it guarantees

| Purpose | Selector |
|---|---|
| prompt input | `#prompt-textarea` |
| send | `#send-button` |
| stop | `#stop-button` |
| reply container | `.assistant-reply` |
| generating indicator | `.generating-spinner` |
| keep working | `#keep-working-btn` |
| create PR | `#create-pr-btn` |
| repository selector | `#repo-select` |
| stop selectors | `.captcha-challenge`, `.manual-verification-wall`, `.login-wall` |
| failure banners | `.session-expired-banner`, `.rate-limit-banner`, `.tool-limit-banner`, `.error-banner` |

## Failure modes

Switch them live with the "Failure mode" select, or from the URL: `?failure=layout_change`,
`session_expired`, `rate_limited`, `tool_limit`, `manual_verification`, `page_reload`.

`layout_change` renames the input's id, which is the provider-redesign case the userscript
must answer with `SELECTOR_NOT_FOUND` and no side effects. `page_reload` dispatches
`mock:reloading-mid-stream` in the middle of a generation so a harness can simulate the
tab going away and assert `UNCERTAIN_SUBMISSION` with no resubmission.
