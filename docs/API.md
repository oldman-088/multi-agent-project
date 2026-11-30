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
