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

- Base path: `/api`.
- JSON request and response bodies (`Content-Type: application/json`).
- Success: `2xx`. Errors return `{ "detail": string }` with a `4xx`/`5xx` status.
- Timestamps are ISO-8601 UTC strings.
- List endpoints return a JSON array (no envelope). The client owns the shape
  below; there is no separate OpenAPI client generated in this slice.

## Type definitions

```ts
type AgentRuntime = "native" | "langgraph" | "software_team";

interface Agent {
  id: string;
  name: string;
  goal: string;
  description?: string;
  runtime: AgentRuntime;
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
  created_at: string;
}

interface Run {
  id: string;
  agent_id: string;
  status: string;
  created_at: string;
}

interface RunEvent {
  event_id: string;
  run_id: string;
  sequence: number;
  event_type: string;
  payload: Record<string, unknown>;
  created_at: string;
}
```

## Endpoints

The table below is the machine-readable index. `frontend/src/api/client.ts`
exports `API_ENDPOINTS`, and a test asserts the two are identical, so the
contract and the implementation can never drift apart.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | /api/agents | List all agents. |
| POST | /api/agents | Create an agent. |
| GET | /api/agents/{id} | Fetch one agent by id. |
| PATCH | /api/agents/{id} | Update an agent. |
| DELETE | /api/agents/{id} | Delete an agent. Returns `204 No Content`. |
| GET | /api/agents/{id}/versions | List the immutable versions of an agent. |
| GET | /api/conversations | List all conversations. |
| POST | /api/conversations | Create a conversation for an agent. |
| GET | /api/conversations/{id}/messages | List the messages of a conversation, oldest first. |
| POST | /api/conversations/{id}/messages | Send a user message; returns the stored user message. |
| GET | /api/runs | List runs (newest first). |
| GET | /api/runs/{id}/events | List a run's events ordered by `sequence`. |

### Agent details

#### `GET /api/agents`
Returns `Agent[]`.

#### `POST /api/agents`
Body: `{ "name": string, "goal": string, "description"?: string, "runtime": AgentRuntime }`
Returns the created `Agent` (`201`).

#### `GET /api/agents/{id}`
Returns `Agent`.

#### `PATCH /api/agents/{id}`
Body: a partial agent (`name`, `goal`, `description`, `runtime`).
Returns the updated `Agent`.

#### `DELETE /api/agents/{id}`
Returns `204` with no body.

#### `GET /api/agents/{id}/versions`
Returns `AgentVersion[]` ordered by `version` ascending.

### Conversation and chat details

#### `GET /api/conversations`
Returns `Conversation[]`.

#### `POST /api/conversations`
Body: `{ "agent_id": string, "title": string }`
Returns the created `Conversation` (`201`).

#### `GET /api/conversations/{id}/messages`
Returns `Message[]`, oldest first.

#### `POST /api/conversations/{id}/messages`
Body: `{ "content": string }`
Returns the stored user `Message` (`201`). The assistant reply is streamed
over `/ws` and persisted by the backend; this endpoint records the request.

### Run details

#### `GET /api/runs`
Returns `Run[]`, newest first.

#### `GET /api/runs/{id}/events`
Returns `RunEvent[]` ordered by `sequence` ascending.
