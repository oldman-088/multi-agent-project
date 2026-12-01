# NEXUS AGENT OS — API Contract (`docs/API.md`)

> **Source of truth.** The frontend must not talk to the network directly. Every
> request goes through `frontend/src/api/client.ts`, which implements exactly the
> endpoints documented here. If a component needs a new endpoint, add it here,
> add the matching method to the client, then use the client from the component.
>
> All paths are **relative** (`/api/...`) so the frontend works standalone (Vite
> proxy) and inside the Electron shell alike. Never hard-code `localhost` or
> `127.0.0.1` in frontend source (AGENTS.md §6).

## OpenAPI specification

The machine-readable OpenAPI spec for the running FastAPI app is generated from
the actual application and committed at `docs/openapi.json`. It is the source of
truth for the request/response schemas, and the endpoint table below reflects
the public contract subset it exposes.

## Conventions

- Base path: `/api` (and `/ws/runs/{id}` for live run event replay/streaming).
- JSON request and response bodies (`Content-Type: application/json`).
- Authentication: every non-public endpoint requires a valid session (`nexus_session`
  HttpOnly cookie or `Authorization: Bearer <token>`). Unauthenticated requests
  receive `401 Unauthorized`; insufficient role permissions receive `403 Forbidden`.
- Success: `2xx`. API handler errors include `{ "detail": string, "error": { "code": string, "message": string } }`; request-validation errors use FastAPI's `{ "detail": [...] }` shape.
- Health: `GET /api/health` is the contract path; `GET /health` is an alias on the
  same handler with the same payload (`status`, `database`, `bridge`,
  `emergency_stop`). Both are public.
- Timestamps are ISO-8601 UTC strings.
- Public list endpoints return a JSON array (no envelope). The test-only conformance app may wrap selected lists in `{ "items": [...], "total": number }` for its legacy envelope checks.
- For `POST /api/runs`, an optional `conversation_id` must be a concrete ID in
  the caller's organization. The `default` alias is supported by conversation
  message routes, but direct run creation rejects it with `422`. Resolving a missing
  `default` conversation creates resources and therefore requires a write-capable role.

## Type definitions

```ts
type AgentRuntime = "native" | "langgraph" | "software_team";

interface AuthStatus {
  initialized: boolean;
}

interface AuthUser {
  id: string;
  email: string;
  role: "owner" | "admin" | "member" | "viewer";
  organization_id: string;
}

interface AuthSessionResponse {
  token: string;
  user: AuthUser;
}

interface Agent {
  id: string;
  name: string;
  goal: string;
  description?: string;
  runtime: AgentRuntime;
  connection_id?: string | null;
  current_version?: number;
  autonomy_level?: number | null;
  enabled?: boolean;
  created_at: string;
  updated_at: string;
}

interface AgentVersion {
  id: string;
  agent_id: string;
  version: number;
  config: Record<string, unknown>;
  created_at: string;
}

interface BrowserDevice {
  id: string;
  name: string;
  userscript_version: string;
  state: string;
  revoked: boolean;
  session_id?: string | null;
  connection_id?: string | null;
  last_seen_at: string;
  created_at: string;
}

interface Conversation {
  id: string;
  agent_id: string;
  title: string;
  created_at: string;
}

interface Message {
  id: string;
  conversation_id: string;
  role: "user" | "assistant" | "tool";
  content: string;
  run_id?: string;
  run_status?: string;
  tool_name?: string;
  pending_approval_id?: string | null;
  created_at: string;
}

interface Run {
  id: string;
  agent_id: string;
  agent_version_id?: string | null;
  conversation_id?: string | null;
  status: string;
  autonomy_level?: number;
  output_text?: string | null;
  error_message?: string | null;
  created_at: string;
  updated_at?: string;
}

interface RunEvent {
  event_id: string;
  run_id: string;
  sequence: number;
  event_type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

interface Approval {
  id: string;
  run_id: string;
  agent_id: string;
  tool_name: string;
  action_type: string;
  arguments: Record<string, unknown>;
  status: "pending" | "approved" | "rejected";
  decided_by?: string | null;
  reason?: string | null;
  decided_at?: string | null;
  created_at: string;
}
```

## Endpoints

The table below is the machine-readable index. `frontend/src/api/client.ts`
exports `API_ENDPOINTS`, and `frontend/src/api/client-contract.test.ts` asserts
the two are identical, so the contract and the implementation can never drift apart.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | /api/health | Public service, database, and bridge health probe. |
| GET | /api/auth/status | Public check indicating whether initial owner setup is complete. |
| POST | /api/auth/setup | First-run creation of the local owner account and organization. |
| POST | /api/auth/login | Authenticate with email and password and issue a session cookie/token. |
| POST | /api/auth/logout | Revoke the active session and clear the session cookie. |
| GET | /api/auth/me | Return the authenticated principal and organization role. |
| GET | /api/agents | List agents in the caller's organization, oldest first; returns `Agent[]`. |
| POST | /api/agents | Create an agent and its initial immutable version. |
| GET | /api/agents/{id} | Fetch one agent by id. |
| PATCH | /api/agents/{id} | Update an agent and record a new immutable version. |
| DELETE | /api/agents/{id} | Delete an agent. Returns `204 No Content`. |
| GET | /api/agents/{id}/versions | List the immutable versions of an agent. |
| GET | /api/connections | List provider connections in the caller's organization. |
| POST | /api/connections | Create a local, browser-session, or API connection. |
| GET | /api/connections/browser/devices | List paired browser devices and tab states. |
| POST | /api/connections/browser/pair/start | Issue a short-lived one-time pairing code from the bridge. |
| POST | /api/connections/browser/pair/complete | Pair a browser device using a valid one-time code. |
| POST | /api/connections/browser/devices/{id}/revoke | Immediately revoke a paired browser device credential. |
| GET | /api/conversations | List all conversations in the caller's organization. |
| POST | /api/conversations | Create a conversation for an agent. |
| GET | /api/conversations/{id}/messages | List the messages of a conversation, oldest first. |
| POST | /api/conversations/{id}/messages | Accept a user message, start the assigned agent run, and return the message with run metadata (`201`). |
| GET | /api/runs | List runs (newest first). |
| POST | /api/runs | Start an agent run directly. |
| GET | /api/runs/{id} | Fetch a single run by id. |
| GET | /api/runs/{id}/events | List a run's events ordered by `sequence` ascending. |
| POST | /api/runs/{id}/cancel | Cancel an active or paused run. |
| POST | /api/runs/{id}/resume | Clear user-wait state and resume a paused run from checkpoint. |
| GET | /api/approvals | List tool/action approval requests (newest first). |
| GET | /api/approvals/{id} | Fetch a single approval request by id. |
| POST | /api/approvals/{id}/decide | Approve or reject a pending approval and resume its run. |
| GET | /api/system/emergency-stop | Read the global kill-switch state. |
| POST | /api/system/emergency-stop | Engage the global kill switch and cancel active runs. |
| POST | /api/system/emergency-stop/clear | Clear the global kill switch (`owner` or `admin`). |

> **Do not add rows to the table above without a matching `API_ENDPOINTS` entry in
> `frontend/src/api/client.ts`.** The table is locked to the client in both
> directions (`frontend/src/api/client-contract.test.ts` and
> `tests/acceptance/test_full_flow.py`), so a row with no client method fails the
> build by design. Endpoints that exist for operators, the orchestrator or
> internal tooling are documented in the appendix below instead.

## WebSocket: `/ws`

The live event channel is the documented `/ws` root; the concrete socket is
`/ws/runs/{run_id}`. It is **not** a REST endpoint, so it does not appear in the
table above, which the frontend client contract parses.

```
GET /ws/runs/{run_id}?after_sequence=<int>&token=<session token>   (Upgrade: websocket)
```

- **Authentication:** the session token is read from the `token` query parameter
  or the `nexus_session` cookie. A missing or invalid credential is refused with
  **4401** before any event is sent.
- **Origin:** the `Origin` header is validated on every handshake (SPEC §3.2).
  An origin outside `NEXUS_ALLOWED_ORIGINS` is refused with **4403**.
- **Authorization:** the run must belong to the caller's organization. An
  unknown run is refused with **4404**; one the caller may not see with **4403**.
- **Replay:** `after_sequence` is an *exclusive* cursor — the socket first sends
  every persisted event with `sequence > after_sequence`, oldest first, then
  streams new events as they are written. Reconnecting with the last received
  `sequence` therefore delivers each event exactly once (SPEC §7).
- **Payload:** the `RunEvent` object defined above (`event_id`, `run_id`,
  `sequence`, `event_type`, `payload`, `created_at`).
- **Refusal codes:** `4401` unauthenticated, `4403` forbidden origin or
  organization, `4404` unknown run.

  How a refusal reaches the client depends on when it happens. All four checks
  run **before** the handshake is accepted, so a real WebSocket client observes
  the refusal as an **HTTP 403** on the upgrade request, not as a close frame on
  an open socket. The numeric codes are still the contract: the endpoint raises
  them through `websocket.close(code=…)`, an in-process ASGI client
  (`fastapi.testclient.TestClient`) observes the code directly, and the codes
  are what a proxy or edge log records. A client must therefore treat
  "HTTP 403 on upgrade" as "socket refused", and may use the code when it is
  available. Every persisted event is still delivered over HTTP via
  `GET /api/runs/{id}/events` for any client that cannot complete the upgrade.

## Internal and operator routes

These endpoints are served by the backend and require a normal session, but they
are **not** part of the dashboard contract: `frontend/src/api/client.ts` has no
method for them, so they cannot appear in the locked table above. They are listed
here so this document accounts for the whole HTTP surface — a test,
`tests/acceptance/test_api_contract.py`, fails if the backend serves a route that
neither the table nor this appendix mentions. The machine-readable copy is
`backend/app/api_contract.py` (`BACKEND_EXTRA_REST_ROUTES`).

- `POST /api/auth/register-org` — Self-service organization registration.
- `POST /api/organizations/members` — Add a member to the caller's organization.
- `POST /api/members` — Alias of the member route above.
- `GET /api/events` — Organization-wide event timeline.
- `POST /api/runs/{id}/start` — Mark a queued run as running.
- `POST /api/runs/{id}/pause` — Pause a running run.
- `POST /api/runs/{id}/complete` — Complete a run and persist its output.
- `GET /api/missions` — List missions.
- `POST /api/missions` — Create a mission and its tasks.
- `GET /api/audit` — Read the organization's audit log.
- `GET /api/audit-logs` — Alias of the audit log.
- `GET /api/kill-switch` — Read the organization kill switch.
- `POST /api/kill-switch` — Engage or clear the organization kill switch.
- `GET /api/tools` — List the tool registry.
- `POST /api/tools/invoke` — Invoke a registered tool directly.
- `POST /api/tools/sync-builtin` — Materialise the built-in tool definitions.
- `GET /api/system/autonomy` — Read the global autonomy ceilings.
- `PUT /api/system/autonomy` — Update the global autonomy ceilings.
- `GET /api/system/action-policy` — Read the action policy.
- `PUT /api/system/action-policy` — Replace the action policy.
- `POST /api/system/action-policy/evaluate` — Evaluate a proposed action.
- `PUT /api/policies/{id}` — Update one action-policy row by autonomy level.
- `POST /api/devices/pair` — Pair a browser device.
- `POST /api/devices/{id}/tabs` — Register a tab for a device.
- `PATCH /api/browser-sessions/{id}` — Update a browser session's state.
- `GET /api/connections/browser/adapters/{id}` — Read a provider adapter document.
- `PUT /api/connections/browser/adapters/{id}` — Replace a provider adapter document.
- `GET /api/connections/{id}/capabilities` — Read a connection's capabilities.

## Agent and chat endpoint details

### `GET /api/agents`

Requires an authenticated organization member (`owner`, `admin`, `member`, or
`viewer`). The response is `200` with an array of `Agent` objects belonging only
to the selected organization, ordered by `created_at` ascending. An organization
with no agents receives `[]`. The response fields are the `Agent` type above;
`description` is omitted when it is `null`. Cross-organization rows are never
included.

```json
[
  {
    "id": "agent_…",
    "name": "Release assistant",
    "goal": "Help prepare release notes",
    "runtime": "native",
    "connection_id": null,
    "current_version": 1,
    "autonomy_level": null,
    "enabled": true,
    "created_at": "2026-01-01T12:00:00Z",
    "updated_at": "2026-01-01T12:00:00Z"
  }
]
```

### `POST /api/conversations/{id}/messages`

Requires an authenticated write-capable member (`owner`, `admin`, or `member`).
The path `id` is a conversation ID in that member's organization. The special
`default` alias resolves the oldest organization conversation; if none exists,
resolving the alias creates the default agent and conversation. A caller without
a write-capable role cannot create those resources or send a message.

Request body:

```json
{
  "content": "Please summarize the latest release changes.",
  "autonomy_level": 1
}
```

`content` is required, trimmed, non-blank, and limited to 120,000 characters.
`autonomy_level` is optional and must be an integer from `0` through `3`; when
omitted, the agent/runtime default is used. The backend sanitizes the content
before persisting it and passing it to the runtime.

A successful send returns `201 Created` with the accepted **user** `Message` and
runtime metadata. The assistant's response is not part of this immediate response;
use the returned `run_id` with the run/event endpoints or `/ws/runs/{id}` to follow
execution and retrieve the conversation history.

```json
{
  "id": "msg_…",
  "conversation_id": "conv_…",
  "role": "user",
  "content": "Please summarize the latest release changes.",
  "run_id": "run_…",
  "run_status": "running",
  "pending_approval_id": null,
  "created_at": "2026-01-01T12:00:00Z"
}
```

The run ID is persisted with the message so it remains available from
`GET /api/conversations/{id}/messages` after a reload. The runtime supplies
`run_status`; `pending_approval_id` is `null` unless the run is waiting for an
approval. Invalid/blank input returns `422`, an unknown or foreign conversation
returns `404`, insufficient permissions return `403`, and an engaged emergency
stop may return `423`.
