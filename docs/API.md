# NEXUS AGENT OS — API Contract (`docs/API.md`)

> **Source of truth.** The frontend must not talk to the network directly. Every
> request goes through `frontend/src/api/client.ts`, which implements exactly the
> endpoints documented here. If a component needs a new endpoint, add it here,
> add the matching method to the client, then use the client from the component.
>
> All paths are **relative** (`/api/...`) so the frontend works standalone (Vite
> proxy) and inside the Electron shell alike. Never hard-code `localhost` or
> `127.0.0.1` in frontend source (AGENTS.md §6).
>
> **One owner per endpoint.** The agent, chat, and event surfaces are served by
> exactly one module each: `backend/app/api/agents.py` (`list_agents`),
> `backend/app/api/chat.py` (`send_chat_message`), and
> `backend/app/api/events.py` (`stream_events`). The "Surface ownership"
> section below maps every endpoint to the module that owns it; the historical
> `backend/app/api/routes_*.py` modules are compatibility aliases that
> re-export those surfaces, never a second implementation.
>
> **Scope of the endpoint index.** The table in "Endpoints" is the contract the
> dashboard client implements. The backend additionally exposes the routes
> described in the "Agents", "Chat", and "Events" sections that the dashboard
> does not consume (the organization event stream and the WebSocket stream);
> those are listed there, not in the client index.

## Conventions

- Base path: `/api` (and `/ws/runs/{id}` for live run event replay/streaming).
- JSON request and response bodies (`Content-Type: application/json`).
- Authentication: every non-public endpoint requires a valid session (`nexus_session`
  HttpOnly cookie or `Authorization: Bearer <token>`). Unauthenticated requests
  receive `401 Unauthorized`; insufficient role permissions receive `403 Forbidden`.
- Success: `2xx`. Errors return `{ "detail": string }` with a `4xx`/`5xx` status.
- Timestamps are ISO-8601 UTC strings.
- List endpoints return a JSON array (no envelope).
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
| GET | /api/agents | List all agents in the caller's organization. |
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
| POST | /api/conversations/{id}/messages | Send a user message and execute the assigned agent run. |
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

## Surface ownership

Every endpoint is served by exactly one module. The agent, chat, and event
surfaces below are the canonical ones for this contract; the `routes_*.py`
modules re-export them for backwards compatibility.

| Surface | Owning module | Entry points | Legacy alias |
| --- | --- | --- | --- |
| Agents | `backend/app/api/agents.py` | `list_agents`, `create_agent`, `get_agent`, `update_agent`, `delete_agent`, `list_agent_versions` | `backend/app/api/routes_agents.py` |
| Chat | `backend/app/api/chat.py` | `list_conversations`, `create_conversation`, `list_messages`, `send_chat_message` | `backend/app/api/routes_runs.py` (run lifecycle only) |
| Events | `backend/app/api/events.py` | `stream_events`, `list_organization_events`, `run_events_websocket` | `backend/app/api/routes/events.py` |

## Agents surface

Owner: `backend/app/api/agents.py`. The router is exposed as `router` and as the
explicit alias `agents_router`; `backend/app/api/routes_agents.py` re-exports
both, so `from backend.app.api import routes_agents` keeps working.

| Endpoint | Handler | Purpose | Roles |
| --- | --- | --- | --- |
| `GET /api/agents` | `list_agents` | The caller's organization agents, oldest first. | any member |
| `POST /api/agents` | `create_agent` | Create an agent and its first immutable version. | `owner`, `admin`, `member` |
| `GET /api/agents/{id}` | `get_agent` | Fetch one agent of the caller's organization. | any member |
| `PATCH /api/agents/{id}` | `update_agent` | Update an agent and record a new immutable version. | `owner`, `admin`, `member` |
| `DELETE /api/agents/{id}` | `delete_agent` | Delete an agent (`204 No Content`). | `owner`, `admin`, `member` |
| `GET /api/agents/{id}/versions` | `list_agent_versions` | The immutable version history, oldest version first. | any member |

Rules:

- **Tenant scoping.** An agent of another organization is reported as `404 Not
  Found`; the existence of the row is never disclosed.
- **Ordering.** `list_agents` returns the agents ordered by `created_at`
  ascending, so the dashboard list is stable.
- **Response shape.** A JSON array of `Agent` objects (no envelope). When the
  backend runs in conformance mode (`NEXUS_ENV=test`) the same list is wrapped
  in `{"items": [...], "total": n}`.
- **Immutable versions.** Every `create_agent`/`update_agent` writes one
  `AgentVersion` row; `update_agent` also increments `current_version`. The
  version history is append-only.
- **Untrusted input.** `name`, `goal`, `description`, and `instructions` are
  sanitized (chain-of-thought stripping, control-character removal, length
  caps) before they are stored.
- **Errors.** `401` unauthenticated, `403` role not permitted, `404` unknown or
  foreign agent, `422` invalid `runtime` (allowed: `native`, `langgraph`,
  `software_team`).

```json
// GET /api/agents
[
  {
    "id": "agent_…",
    "name": "Ops Specialist",
    "goal": "Refined v2 goal",
    "runtime": "native",
    "connection_id": null,
    "current_version": 2,
    "autonomy_level": null,
    "enabled": true,
    "created_at": "2026-11-29T13:00:00+00:00",
    "updated_at": "2026-11-29T13:05:00+00:00"
  }
]
```

## Chat surface

Owner: `backend/app/api/chat.py`. The router is exposed as `router` and as the
explicit alias `chat_router`.

| Endpoint | Handler | Purpose | Roles |
| --- | --- | --- | --- |
| `GET /api/conversations` | `list_conversations` | The caller's organization conversations, oldest first. | any member |
| `POST /api/conversations` | `create_conversation` | Create a conversation for one of the caller's agents. | `owner`, `admin`, `member` |
| `GET /api/conversations/{id}/messages` | `list_messages` | The messages of a conversation, oldest first. | any member |
| `POST /api/conversations/{id}/messages` | `send_chat_message` | Store the user message and start the agent run that answers it. | `owner`, `admin`, `member` |

### `send_chat_message` semantics

1. The conversation is resolved. The literal id `default` is an alias: it
   resolves to the organization's first conversation and creates one (plus the
   organization's default agent) when there is none. Resolving that alias may
   write, so it requires a write-capable role.
2. The message body is sanitized, stored as a `user` message, and committed
   **before** the run starts, so the transcript never loses a message.
3. The agent run that answers the message is started. When the run stops on a
   gated tool call, the response carries the `pending_approval_id` that
   `POST /api/approvals/{id}/decide` resolves.
4. The response is the stored `Message` plus the run handle: `run_id`,
   `run_status`, and `pending_approval_id`.

```json
// POST /api/conversations/{id}/messages → 201
{
  "id": "msg_…",
  "conversation_id": "conv_…",
  "role": "user",
  "content": "Record release note",
  "created_at": "2026-11-29T13:10:00+00:00",
  "run_id": "run_…",
  "run_status": "running",
  "pending_approval_id": null
}
```

Rules:

- **Tenant scoping.** A conversation of another organization is reported as
  `404 Not Found`.
- **Errors.** `401` unauthenticated, `403` role not permitted, `404` unknown or
  foreign conversation, `422` empty or oversized `content`, `423` the global
  emergency stop is engaged.

## Events surface

Owner: `backend/app/api/events.py`. The router is exposed as `router` and as the
explicit alias `events_router`; `backend/app/api/routes/events.py` re-exports
both.

| Endpoint | Handler | Purpose | Client |
| --- | --- | --- | --- |
| `GET /api/runs/{id}/events` | `stream_events` | The durable event timeline of one run. | dashboard |
| `GET /api/events` | `list_organization_events` | The organization-wide event stream, filterable by `event_type`. | backend only |
| `WS /ws/runs/{id}` | `run_events_websocket` | Live stream: durable replay first, then the bus fan-out. | dashboard |

### Event object

Every event is the normalized SPEC §7 shape. `sequence` is monotonic per run
for the run timeline and monotonic per organization for the organization
stream; `after_sequence` is always **exclusive**.

```json
{
  "event_id": "evt_…",
  "event_version": 1,
  "organization_id": "org_…",
  "run_id": "run_…",
  "task_id": null,
  "agent_id": "agent_…",
  "correlation_id": "run_…",
  "sequence": 3,
  "event_type": "agent.stream",
  "timestamp": "2026-11-29T13:10:01+00:00",
  "created_at": "2026-11-29T13:10:01+00:00",
  "source_runtime": "native",
  "payload": { "text": "…" }
}
```

### Replay cursor

- `after_sequence` is exclusive: the first returned event has
  `sequence > after_sequence`. Paging with the cursor therefore visits every
  event exactly once — no repeats, no gaps.
- `GET /api/runs/{id}/events` returns the run's events ordered by `sequence`
  ascending; `GET /api/events` returns the organization's events ordered by
  `sequence` ascending and can be narrowed with `event_type`.
- The WebSocket stream replays the same durable events first and then continues
  with the live fan-out, deduplicated by `sequence`, so a client that
  reconnects with `?after_sequence=<last seen>` observes a continuous stream.

### WebSocket protocol

- **Path:** `/ws/runs/{run_id}`.
- **Authentication:** the `nexus_session` cookie, or `?token=<session token>`
  for clients that cannot send cookies. An unauthenticated socket is closed
  with `4401`.
- **Origin:** a request with an `Origin` header that is not in the configured
  allow-list is closed with `4403`.
- **Tenant scoping:** an unknown or foreign run is closed with `4404`; a
  forbidden run with `4403`.
- **Cursor:** `?after_sequence=<last seen sequence>` replays only newer events.
- **Frames:** each frame is one event object as shown above.

### Event creation

Event *creation* is not part of this surface. Every state-changing route writes
its events to the outbox inside its own transaction
(`event_service.append_event` / `EventService.emit`, the SPEC §10 pattern), and
these routes only expose the resulting timeline. Payloads are secret-redacted
before they are stored, and an unknown `event_type` is refused before anything
is written.
