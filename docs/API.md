# NEXUS AGENT OS — API Contract (`docs/API.md`)

> **Source of truth.** The frontend must not talk to the network directly. Every
> request goes through `frontend/src/api/client.ts`, which implements exactly the
> endpoints documented here. If a component needs a new endpoint, add it here,
> add the matching method to the client, then use the client from the component.
>
> All paths are **relative** (`/api/...`) so the frontend works standalone (Vite
> proxy) and inside the Electron shell alike. Never hard-code `localhost` or
> `127.0.0.1` in frontend source (AGENTS.md §6).

## Conventions

- Base path: `/api` (and `/ws/runs/{id}` for live run event replay/streaming).
- JSON request and response bodies (`Content-Type: application/json`).
- Authentication: every non-public endpoint requires a valid session (`nexus_session`
  HttpOnly cookie or `Authorization: Bearer <token>`). Unauthenticated requests
  receive `401 Unauthorized`; insufficient role permissions receive `403 Forbidden`.
- Success: `2xx`. API handler errors include `{ "detail": string, "error": { "code": string, "message": string } }`; request-validation errors use FastAPI's `{ "detail": [...] }` shape.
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
