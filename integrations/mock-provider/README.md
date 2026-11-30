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
| terms prompt | `.terms-prompt` |

## Failure modes

Switch them live with the "Failure mode" select, or from the URL: `?failure=layout_change`,
`timeout`, `error`, `session_expired`, `rate_limited`, `tool_limit`, `manual_verification`,
`captcha`, `login_wall`, `terms_prompt`, `page_reload`.

The specification (§6 Phase 1.2) names seven of them — layout change, timeout, error
message, session expired, rate limited, manual verification screen, tool-call limit
reached — and all seven are implemented; `captcha`, `login_wall` and `terms_prompt` add
the three stop screens the adapter declares, and `page_reload` is the extra one the
`UNCERTAIN_SUBMISSION` scenario needs. `mock.js` exports the list as
`MockProvider.FAILURE_MODES`, so a test can assert that the dropdown and the script agree.

| Mode | What the page does | What the userscript must answer |
|---|---|---|
| `layout_change` | Renames the input's id, so the adapter's selector misses it. | `SELECTOR_NOT_FOUND`, no side effects. |
| `timeout` | Accepts the prompt and then never finishes: the generating indicator stays up. | `GENERATION_TIMEOUT` at the reader's hard ceiling. |
| `error` | Shows the error banner instead of generating. | `SEND_FAILED` (the adapter declares `.error-banner`). |
| `session_expired` | Shows the session-expired banner. | `SESSION_EXPIRED`. |
| `rate_limited` | Shows the rate-limit banner. | `RATE_LIMITED`. |
| `tool_limit` | Shows the tool-call-limit banner. | `TOOL_CALL_LIMIT`. |
| `manual_verification` | Shows the verification wall. | `USER_ACTION_REQUIRED` — never interacted with. |
| `captcha` | Shows the security challenge. | `USER_ACTION_REQUIRED` — never solved or bypassed. |
| `login_wall` | Shows the sign-in wall. | `SESSION_EXPIRED`. |
| `terms_prompt` | Shows the terms prompt. | `USER_ACTION_REQUIRED` — the terms are never accepted. |
| `page_reload` | Dispatches `mock:reloading-mid-stream` in the middle of a generation. | `UNCERTAIN_SUBMISSION` with no resubmission. |

Switching the mode back to "none" repairs the page: a `layout_change` renames the input
back to `prompt-textarea`, so the failure-mode switcher can undo a layout change instead
of only ever breaking the page.

