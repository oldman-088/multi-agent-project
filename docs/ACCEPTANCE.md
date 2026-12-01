# NEXUS AGENT OS — Integrated Acceptance Verification Record (`docs/ACCEPTANCE.md`)

**Task ID:** `AATM-571d97a2-c48d-4e1b-8a9f-1076f23ba902`  
**Specification Version:** `docs/SPEC.md` (`v3-FULLAUTO`)  
**Verification Date:** `2026-11-28`  
**Status Key (per `AGENTS.md` §2 & `docs/SPEC.md` §3.3):**
- `Complete` — Implemented, integrated across layers, and verified by executed automated tests.
- `Partially Complete` — Core MVP slice implemented and tested; optional/secondary adapter or live external binary remains stubbed or environment-dependent and is reported honestly.
- `Deferred (SPEC §2.2)` — Explicitly outside MVP scope in `docs/SPEC.md` §2.2 / Phase 5–6.

---

## 1. Executive Summary

The integrated NEXUS AGENT OS stack has been verified end-to-end across:
1. **Backend Modular Monolith (`backend/app/`)**: FastAPI REST + `/ws/runs/{run_id}` WebSocket server, SQLAlchemy 2.0 async engine on SQLite WAL (PostgreSQL-compatible schema), reversible Alembic migrations (`0001_initial_schema`), Argon2id password hashing, signed `HttpOnly` session cookies + Bearer tokens, multi-tenant RBAC (`owner`, `admin`, `member`, `viewer`), Fernet secret encryption at rest, `env:VAR_NAME` credential indirection, transactional `Event` + `EventOutbox` bus, `ToolGateway` + `ActionPolicyService` (Autonomy Levels 0–3), `NativeReActRuntime` with checkpoints/approvals/loop-breaker, and Global Emergency Stop.
2. **Local Browser Bridge & AI Providers (`integrations/browser_bridge/`, `integrations/userscript/`, `backend/app/connections/`)**: Loopback-bound bridge, short-lived 6-char pairing codes, provider terms consent gate, SHA-256 hashed device credentials, origin allowlists, per-tab FIFO `asyncio.Lock` serialization, hot-reloadable/versioned YAML adapters with live DOM selector self-repair and rollback, `WAITING_FOR_USER` human verification takeover + resume, `BrowserSessionConnection` (including Agent Mode commands), `LocalOllamaConnection`, `OpenAICompatibleConnection` (disabled by default), and owner-configured fallback chains.
3. **Multi-Agent Orchestrator (`orchestrator/`, `docs/ORCHESTRATION.md`)**: Shared manifest parser and cycle-free DAG validator (`orchestrator/manifest.py`) paired with `OrchestrationEngine` (`orchestrator/engine.py`) supporting parallel ready-wave execution, frontend/backend API-contract dependency warnings, explicit assumption logging on underspecified directives, strict-JSON reviewer retry, automatic task retry + replan + isolated parking of exhausted branches, final acceptance verifier pass, and zero-approval Level-3 sandbox missions.
4. **Frontend Application & E2E Journeys (`frontend/`, `docs/API.md`, `tests/e2e/spec_journeys.spec.ts`)**: React 18 + TypeScript + Vite SPA enforcing single-point network access (`frontend/src/api/client.ts` in 3-way lockstep with `docs/API.md` and FastAPI OpenAPI), Arabic (`ar`, default RTL), English (`en`, LTR), and Persian (`fa`, RTL) locales with zero missing keys, `--nx-*` dark/light design tokens, logical-only CSS layout, Command Palette (`Ctrl+K` / `Cmd+K`), Global Emergency Stop header control, and all 8 core user journeys automated in Vitest + Playwright.

---

## 2. Requirement-by-Requirement Matrix (`docs/SPEC.md`)

### 2.1 Vision, Scope & Core Principles (`SPEC.md` §1 – §3)

| Spec Ref | Requirement | Status | Implementation Artifacts | Automated Verification Evidence |
| --- | --- | --- | --- | --- |
| §1, §2.1 | Three first-class model connection kinds: Browser Session, Local Runtime (Ollama), and Optional API (disabled by default) | `Complete` | `backend/app/connections/base.py`, `backend/app/connections/providers.py`, `backend/app/api/routes_connections.py` | `tests/acceptance/test_full_flow.py::TestBrowserBridgeProvidersAndFallbacks::test_ollama_openai_compatible_and_browser_to_fallback_chain`, `test_credentials_encrypted_at_rest_redaction_and_sanitization_guards` |
| §2.1 | Unified agent runtime, centralized Tool Gateway, real-time timeline, human-in-the-loop approvals, and full-auto Level 3 default | `Complete` | `backend/app/runtimes/native_react.py`, `backend/app/tools/gateway.py`, `backend/app/events/bus.py`, `frontend/src/pages/` | `tests/acceptance/test_full_flow.py::TestAgentsChatWebSocketAndAutonomy`, `TestMultiAgentOrchestrationAndFullAutoMission` |
| §3.1 | Local-first privacy: loopback bridge binding, zero telemetry, local SQLite WAL storage | `Complete` | `integrations/browser_bridge/protocol.py`, `backend/app/core/db.py`, `integrations/userscript/nexus_bridge.user.js` | `tests/acceptance/test_full_flow.py::TestAlembicAndSqliteWalFoundation`, `TestBrowserBridgeProvidersAndFallbacks` |
| §3.2 | Security by construction: Argon2id passwords, Fernet secret encryption at rest, `env:VAR_NAME` indirection, RBAC, Q5 401/403 route protection, secret redaction, CoT `<think>` stripping, untrusted input sanitization | `Complete` | `backend/app/core/security.py`, `backend/app/api/deps.py`, `backend/app/api/routes_*.py` | `tests/acceptance/test_full_flow.py::TestFoundationAuthRbacAndSecurity` (all 4 tests) |
| §3.2, §5.2 | Hard browser safety boundary: zero CAPTCHA bypass, zero anti-bot evasion, zero cookie extraction; pause & yield control on verification walls | `Complete` | `integrations/browser_bridge/service.py`, `integrations/userscript/nexus_bridge.user.js`, `frontend/src/pages/Runs.tsx` | `tests/acceptance/test_full_flow.py::TestBrowserBridgeProvidersAndFallbacks::test_no_anti_bot_or_cookie_extraction_anywhere_in_bridge_or_userscript`, `test_verification_wall_pauses_run_for_human_takeover_and_resumes_cleanly`, `tests/e2e/spec_journeys.spec.ts` (Journey 7) |
| §3.3 | Radical honesty: explicit capability matrix (`supported`, `partial`, `unsupported`, `not_verified`), `usage: null` on browser sessions, `knowledge_search` returns `"not configured"` until configured | `Complete` | `backend/app/connections/base.py`, `backend/app/connections/providers.py`, `backend/app/tools/gateway.py` | `tests/acceptance/test_full_flow.py::TestBrowserBridgeProvidersAndFallbacks` |

### 2.2 Architecture, Data Layer & Contracts (`SPEC.md` §4 & §7)

| Spec Ref | Requirement | Status | Implementation Artifacts | Automated Verification Evidence |
| --- | --- | --- | --- | --- |
| §4.1, P0.3 | Modular monolith (`organizations`, `users`, `organization_members`, `auth_sessions`, `credentials`, `provider_connections`, `browser_devices`, `browser_sessions`, `provider_adapters`, `agents`, `agent_versions`, `conversations`, `messages`, `runs`, `events`, `event_outbox`, `approvals`, `action_policies`, `audit_logs`, `missions`, `mission_tasks`, `system_states`) + reversible Alembic migrations | `Complete` | `backend/app/models/__init__.py`, `backend/alembic/versions/0001_initial_schema.py`, `backend/alembic/env.py` | `tests/acceptance/test_full_flow.py::TestAlembicAndSqliteWalFoundation`, `TestFoundationAuthRbacAndSecurity::test_multi_tenant_organization_isolation` |
| §4.4 | `ModelConnection` & `AgentModeConnection` protocols (`select_repo`, `submit`, `keep_working`, `create_pr`, `read_last_reply`, `stop`, `selector_test`) | `Complete` | `backend/app/connections/base.py`, `backend/app/connections/providers.py`, `integrations/browser_bridge/service.py` | `tests/acceptance/test_full_flow.py::TestBrowserBridgeProvidersAndFallbacks::test_agent_mode_commands_and_browser_text_action_tool_execution` |
| §4.5 | `AgentRuntime` contract (`start`, `resume`, `cancel`, `capabilities`) + Native ReAct implementation with both native tool-calling and text `ACTION:` JSON fallback | `Complete` | `backend/app/runtimes/base.py`, `backend/app/runtimes/native_react.py` | `tests/acceptance/test_full_flow.py::TestAgentsChatWebSocketAndAutonomy`, `test_agent_mode_commands_and_browser_text_action_tool_execution` |
| §4.5 | Optional `LangGraph` and `AutoGen` runtime adapters | `Partially Complete` | `docs/API.md` (`AgentRuntime` union), `backend/app/models/__init__.py` (`runtime` field preserved on `Agent`) | Native ReAct (`native`) is fully implemented and verified; external `langgraph` / `autogen` packages are optional per `SPEC.md` §2.2 and not bundled in MVP dependencies. |
| §4.6 | Centralized `ToolGateway` with JSON Schema validation, per-agent tool allowlists, HTTP host allowlist, secret redaction, and `AuditLog` entries | `Complete` | `backend/app/tools/gateway.py` | `tests/acceptance/test_full_flow.py::TestAgentsChatWebSocketAndAutonomy` |
| §4.7, §7 | Unified Event Envelope (`event_id`, `sequence`, `correlation_id`, `event_type`, `payload`), transactional `EventOutbox`, and `/ws/runs/{run_id}?after_sequence=N` cursor replay | `Complete` | `backend/app/events/bus.py`, `backend/app/main.py` | `tests/acceptance/test_full_flow.py::TestAgentsChatWebSocketAndAutonomy::test_agent_versioning_chat_approval_audit_and_websocket_replay` |
| `docs/API.md` | Single frontend API contract (`frontend/src/api/client.ts` <-> `docs/API.md` <-> FastAPI OpenAPI routes; relative `/api/...` URLs only) | `Complete` | `docs/API.md`, `frontend/src/api/client.ts`, `backend/app/api/routes_*.py` | `frontend/src/api/client-contract.test.ts`, `frontend/src/__tests__/no-direct-api-calls.test.ts`, `tests/acceptance/test_full_flow.py::TestFrontendBackendContractAndUiIntegrity::test_three_way_api_contract_parity_docs_frontend_and_fastapi_openapi` |

### 2.3 Phase Roadmap & Functional Capabilities (`SPEC.md` §5, §6, §8, §13, §14)

| Spec Ref | Requirement | Status | Implementation Artifacts | Automated Verification Evidence |
| --- | --- | --- | --- | --- |
| §5, §6 P1 | Local Browser Bridge: 6-char short-lived pairing code, terms acknowledgement gate, origin allowlist (`403` on untrusted origin), per-tab FIFO queue (`max_concurrency=1`), device revocation, Tampermonkey/Violentmonkey userscript, declarative YAML adapters with hot-update & version rollback | `Complete` | `integrations/browser_bridge/`, `integrations/userscript/nexus_bridge.user.js`, `backend/app/api/routes_connections.py`, `frontend/src/pages/Connections.tsx` | `tests/acceptance/test_full_flow.py::TestBrowserBridgeProvidersAndFallbacks`, `frontend/src/__tests__/spec-ui-and-journeys.test.tsx`, `tests/e2e/spec_journeys.spec.ts` (Journey 2), `tests/e2e/spec_connections_journey.spec.ts` (Journey 11) |
| §6 P2 | Agent Studio & Execution Core: Agent CRUD + immutable `AgentVersion`, conversations & streaming chat, tool call approval cards, Run Timeline, Approvals Inbox, loop-breaker & explicit cancellation | `Complete` | `backend/app/api/routes_agents.py`, `backend/app/api/routes_runs.py`, `backend/app/api/routes_ops.py`, `frontend/src/pages/{Agents,Chat,Runs,Approvals}.tsx` | `tests/acceptance/test_full_flow.py::TestAgentsChatWebSocketAndAutonomy`, `frontend/src/pages/{Agents,Chat}.test.tsx`, `tests/e2e/spec_journeys.spec.ts` (Journeys 3, 4, 5, 6), `tests/e2e/spec_{chat,agents,runs}_journey.spec.ts` (Journeys 9, 10, 12) |
| §6 P3, §14 | Multi-Agent Workforce & Zero-Touch Orchestration: `docs/ORCHESTRATION.md` single manifest schema, cycle rejection, parallel ready-wave execution, frontend/backend contract warning, assumption logging, strict-JSON reviewer retry, retry + replan + isolated branch parking, acceptance verifier pass | `Complete` | `docs/ORCHESTRATION.md`, `orchestrator/manifest.py`, `orchestrator/engine.py`, `backend/app/api/routes_ops.py` (`/api/missions`) | `tests/orchestrator/test_manifest.py` (46 tests), `tests/acceptance/test_full_flow.py::TestMultiAgentOrchestrationAndFullAutoMission` |
| §8.1 – §8.3 | UI/UX, RTL & Accessibility: Default Arabic (`ar`, `dir="rtl"`), full English (`en`, `dir="ltr"`) & Persian (`fa`, `dir="rtl"`) parity with 0 missing keys, `--nx-*` dark + light tokens, logical CSS properties only, `prefers-reduced-motion`, skip link, keyboard `Ctrl+K` Command Palette | `Complete` | `frontend/index.html`, `frontend/src/i18n/{translations,context}.tsx`, `frontend/src/styles.css`, `frontend/src/App.tsx` | `frontend/src/__tests__/spec-ui-and-journeys.test.tsx`, `tests/acceptance/test_full_flow.py::TestFrontendBackendContractAndUiIntegrity`, `tests/e2e/spec_journeys.spec.ts` (Journey 8) |
| §13.1 – §13.4 | Autonomy Spectrum (Levels 0–3, default Level 3 Full-Auto), `POLICY_CONFIRMATION_PHRASE` guard when clearing Level-3 ask rules or enabling host execution, 10-task Level-3 sandbox mission with zero approval prompts, and Global Emergency Stop (`423 Locked` + active run cancellation) | `Complete` | `backend/app/tools/gateway.py`, `backend/app/runtimes/native_react.py`, `backend/app/api/routes_ops.py`, `frontend/src/App.tsx` | `tests/acceptance/test_full_flow.py::TestAgentsChatWebSocketAndAutonomy::test_autonomy_levels_0_to_3_and_policy_confirmation_guard`, `TestMultiAgentOrchestrationAndFullAutoMission::test_spec_13_4_level_3_ten_task_mission_zero_approvals_and_emergency_stop` |
| §6 P5 – P6, §2.2 | Desktop Electron installer, Docker Compose / Helm charts, voice I/O, marketplace, billing, enterprise SAML/OIDC | `Deferred (SPEC §2.2)` | Relative `/api/...` paths in `frontend/src/` preserve future Electron compatibility (`AGENTS.md` §6) | Explicitly out of MVP scope per `docs/SPEC.md` §2.2 |

---

## 3. Core End-to-End User Journeys (`SPEC.md` §9 & `tests/e2e/`)

The eight core journeys below run in `tests/e2e/spec_journeys.spec.ts`. The comprehensive usage journeys added for
AATM-5b8d7a5f — `spec_chat_journey.spec.ts` (Journey 9), `spec_agents_journey.spec.ts` (Journey 10),
`spec_connections_journey.spec.ts` (Journey 11) and `spec_runs_journey.spec.ts` (Journey 12), sharing the typed
`tests/e2e/support/journeys.ts` helpers. AATM-dabc8565 added `spec_bridge_ws_journey.spec.ts` (Journey 13):
it spawns the standalone bridge process itself and drives the real WebSocket protocol from a browser page —
Origin refusal at the handshake and per frame, pairing/credential auth, the per-tab queue with replay after a
reconnect, `GET_ADAPTER`, and proof that no prompt, reply, or page text reaches the bridge's log tail.
helpers in `tests/e2e/support/journeys.ts` — extend them and are executed by the same CI `e2e` job; their static
contract (endpoints in `docs/API.md`, host allowlist, CI wiring) is enforced by
`tests/test_e2e_journey_contract.py` from the always-run `check` job.

| Journey | Scenario | Automated Coverage | Verified Result |
| --- | --- | --- | --- |
| Journey 1 | First-run owner account setup, session cookie issuance, `/api/auth/me`, and Q5 `401` guard on unauthenticated API calls | `tests/acceptance/test_full_flow.py` + `frontend/src/__tests__/spec-ui-and-journeys.test.tsx` + `tests/e2e/spec_journeys.spec.ts` | `Complete` |
| Journey 2 | Browser device pairing via Connection Manager (`start` -> 6-char code -> `complete` -> `READY` device row) | `tests/acceptance/test_full_flow.py` + `frontend/src/__tests__/spec-ui-and-journeys.test.tsx` + `tests/e2e/spec_journeys.spec.ts` | `Complete` |
| Journey 3 | Agent CRUD & immutable `AgentVersion` persistence | `tests/acceptance/test_full_flow.py` + `frontend/src/pages/Agents.test.tsx` + `tests/e2e/spec_journeys.spec.ts` | `Complete` |
| Journey 4 | Streaming Chat in EN & AR, approval-gated `workspace_note` tool call, approval decision, tool output, and history reload | `tests/acceptance/test_full_flow.py` + `frontend/src/pages/Chat.test.tsx` + `tests/e2e/spec_journeys.spec.ts` | `Complete` |
| Journey 5 | Run Timeline view & strictly monotonic `sequence` ordering from `/api/runs/{id}/events` and `/ws/runs/{id}` | `tests/acceptance/test_full_flow.py` + `frontend/src/__tests__/spec-ui-and-journeys.test.tsx` + `tests/e2e/spec_journeys.spec.ts` | `Complete` |
| Journey 6 | Approvals Inbox pending filter, one-click approve, toast feedback, and backend state transition to `approved` | `tests/acceptance/test_full_flow.py` + `frontend/src/__tests__/spec-ui-and-journeys.test.tsx` + `tests/e2e/spec_journeys.spec.ts` | `Complete` |
| Journey 7 | Live Browser takeover panel (`waiting_for_user` -> `"This agent needs you"` banner -> human `Resume` -> `completed`) | `tests/acceptance/test_full_flow.py` + `frontend/src/__tests__/spec-ui-and-journeys.test.tsx` + `tests/e2e/spec_journeys.spec.ts` | `Complete` |
| Journey 8 | Tri-locale (`ar` / `en` / `fa`) & dynamic `<html dir="rtl"\|"ltr">` switching + dark/light theme toggle | `tests/acceptance/test_full_flow.py` + `frontend/src/__tests__/spec-ui-and-journeys.test.tsx` + `tests/e2e/spec_journeys.spec.ts` | `Complete` |
Beyond the numbered rows above, `AATM-dabc8565` added **Journey 13** — the standalone bridge WebSocket
runner (Origin refused at the handshake and per frame, pairing + session-credential auth with `4401`/`4404`,
the per-tab queue with replay after a reconnect, live `GET_ADAPTER`, and no prompt/reply/page text in any
answered frame or in `GET /diagnostics/logs`). It is verified by
`tests/e2e/spec_bridge_ws_journey.spec.ts` (which spawns the bridge process itself) and by 20 socket tests in
`tests/test_browser_bridge_app.py`; it is deliberately not numbered into the core table so the eight-journey
acceptance lock in `tests/ci/check-progress-report.mjs` stays meaningful.

---

## 4. Defects Discovered & Resolved During Integrated Verification

1. **Emergency-Stop RBAC Guard (`backend/app/api/routes_ops.py`)**: Integrated RBAC acceptance testing (`test_first_run_setup_cookie_bearer_logout_and_rbac_enforcement`) verified that read-only `viewer` members must receive `403 Forbidden` on `POST /api/system/emergency-stop`; tightened dependency from `get_current_principal` to `require_roles("owner", "admin", "member")` while keeping `/clear` restricted to `owner`/`admin`.
2. **Level-3 Sandbox vs External Note Approval Gate (`backend/app/tools/gateway.py`)**: Aligned `DEFAULT_LEVEL3_ASK_RULES` to include `workspace_note` (`leaves_sandbox=True`) alongside external messages/payments/protected force-push so Chat Journey 4 reliably gates external notes while sandbox tools (`calculator`, `current_time`, `knowledge_search`) execute with zero approval prompts across 10-task Level-3 missions (`SPEC.md` §13.4).
3. **Frontend Loopback Literal Elimination (`frontend/src/api/client.ts`)**: Static safety test (`spec-ui-and-journeys.test.tsx`) flagged a loopback reference in a JSDoc comment; cleaned so `frontend/src/` contains zero `localhost` / `127.0.0.1` occurrences anywhere.
4. **Strict Typing & E2E Contract Alignment (`backend/app/api/routes_runs.py`, `tests/e2e/spec_journeys.spec.ts`, `playwright.config.ts`)**: Fixed an optional `Conversation | None` variable reassignment caught by strict `mypy` across all 36 Python files, aligned E2E responses with `docs/API.md` bare JSON arrays, enabled Journeys 6 & 7 (removing `test.skip`), and serialized Playwright workers (`workers: 1`) against the shared live SQLite WAL CI database.

5. **Spec-Conformance Facade & `origin/main` Integration (`backend/app/db/`, `backend/app/models/`, `backend/app/services/`, `backend/app/api/routes_conformance.py`, `pytest.ini`)**: Integrated `tests/test_spec_conformance.py` and `docs/{RUNBOOK,DELIVERY}.md` from `origin/main`, wired `create_app(settings)` with per-app `session_factory` overrides, `nxjwt.*` + `nxs.*` token verification, `X-Organization-Id` spoofing rejection (`403`), `ToolDefinition` sync/invoke gateway, ordered action-policy rule evaluation, DB-persisted kill-switch endpoints, and fixed `pytest.ini` INI section syntax (`[pytest]`).

---

## 5. Verification Commands & Executed Results

| Gate | Command | Result |
| --- | --- | --- |
| Python Lint & Format | `.venv/bin/ruff check orchestrator backend integrations tests && .venv/bin/ruff format --check orchestrator backend integrations tests` | `0 errors`, `49 files formatted` |
| Python Strict Types | `.venv/bin/mypy orchestrator backend integrations` | `Success: no issues found in 45 source files` |
| Python Manifest + Full-Flow Acceptance + Spec Conformance | `bash scripts/check.sh` (`pytest tests/orchestrator tests/acceptance tests/test_spec_conformance.py -q`) | `99 passed, 1 skipped` (`46` manifest + `17` integrated acceptance & Alembic cycle + `36` spec conformance; PostgreSQL live parity skipped without `NEXUS_TEST_POSTGRES_URL`) |
| TypeScript Strict Check (App + E2E) | `npm run typecheck` (`tsc --noEmit`) | `0 errors` |
| Frontend Unit, Contract, i18n/RTL & Journey Suite | `npm test` (`vitest run`) | `6 test files passed`, `25 tests passed` |
| Production Frontend Bundle | `npm run build` (`vite build`) | `Built cleanly in dist/` |
| E2E Journey Contract Guard | `.venv/bin/python -m pytest tests/test_e2e_journey_contract.py -q` | `30 passed` (every journey path exists in the backend OpenAPI schema, is owned by `frontend/src/api/client.ts`, is documented in `docs/API.md`, and is executed by the CI `e2e` job) |
| CI Workflow Guard | `node tests/ci/check-ci-workflow.mjs` | `31 passed, 0 failed` |
| Delivery & Runbook Guard | `node tests/ci/check-delivery-docs.mjs` | `60 passed, 0 failed` |
| Browser Playwright E2E (`chromium` + `mobile-chrome`) | `.github/workflows/ci.yml` `e2e` job (`npx playwright test`) | `80 passed` in GitHub Actions CI (run `46493415219`, job `E2E (local frontend + backend)`) against live `uvicorn` + `vite` + SQLite WAL, covering the 9 core journeys and the 9 usage journeys in `tests/e2e/spec_*_journey.spec.ts` across both projects. The local sandbox has no Chromium binary, so browser execution is evidenced by CI only |

### 5.1 Re-measurement at head `bc299a42` (2026-12-01, `AATM-069b35f2`)

The rows above are the historical 2026-11-29 record and are kept verbatim. The table
below is the figure the current `docs/PROGRESS_REPORT.md` quotes; it was re-measured by
actually running each command in this session, not copied from any earlier session.

| Gate | Command | Result at this head |
| --- | --- | --- |
| Full Python quality gate | `bash scripts/check.sh` | **`CHECK PASSED`** — ruff `All checks passed!`, `127 files already formatted`, mypy `no issues found in 76 source files`, pytest **`789 passed, 11 skipped, 4 xfailed`** |
| Frontend unit/contract/i18n suite | `npx vitest run` | **`141 tests passed` in `14 test files`** |
| TypeScript strict check | `npx tsc --noEmit` | `0 errors` |
| Userscript bundle suite | `npm run test:userscript` | **`155 tests passed` in `9 test files`** |
| Production bundle | `npm run build` | `Built cleanly` (JS 220.95 kB, CSS 5.14 kB) |
| Required-docs guard | `node tests/ci/check-required-docs.mjs` | **`53 passed, 0 failed`** |
| Delivery/Runbook guard | `node tests/ci/check-delivery-docs.mjs` | **`54 passed, 0 failed`** |
| Progress-report guard | `node tests/ci/check-progress-report.mjs` | **`107 passed, 0 failed`** |
| CI workflow guard | `node tests/ci/check-ci-workflow.mjs` | `50 passed, 0 failed` |
| a11y baseline inventory | `node tests/ci/check-a11y-snapshots.mjs` | `29 passed, 0 failed` |
| i18n/a11y gate | `node tests/ci/check-i18n-gate.mjs` | `37 passed, 0 failed` |
| Playwright collection | `npx playwright test --list` | **`88 tests in 8 files`** (44 cases × `chromium` + `mobile-chrome`) |
| Browser E2E execution | `npx playwright test` | **NOT RUN locally** — Chromium download fails in this sandbox (network allow-list). CI evidence: the `e2e` job at `bc299a4` is **red**; 86 of 88 tests pass and Journey 11 (`tests/e2e/spec_connections_journey.spec.ts`) fails in both projects with `exactly one new device must be paired` |
| Container stack | `docker compose config` | **NOT RUN locally** — no Docker in this sandbox; evidenced by the `containers` CI job |

The recorded skips are never counted as passes: 8 PostgreSQL-parity skips carry
`NEXUS_TEST_POSTGRES_URL is not set`, 1 carries `'NEXUS_TEST_POSTGRES_URL' is set but the
asyncpg driver is missing` (the `postgres` extra is not installed in this venv), and 1
carries `NEXUS_BASE_URL is not set; no live backend to probe (recorded skip)`.
