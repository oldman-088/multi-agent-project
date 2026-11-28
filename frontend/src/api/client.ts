/**
 * Typed API client — the ONLY place in the frontend that performs network
 * requests.
 *
 * Every component consumes this module and nothing else for data. Pages never
 * call `fetch` / `XMLHttpRequest` / any transport directly, so the contract in
 * `docs/API.md` has exactly one implementation to keep in sync.
 *
 * All URLs are relative (`/api/...`) per AGENTS.md §6: the frontend never
 * hard-codes `localhost` / `127.0.0.1`. The Vite dev server proxies `/api` to
 * the backend.
 */

/** Base path for every endpoint. Overridable for tests / non-standard hosts. */
export const API_BASE = '/api';

/**
 * Machine-readable endpoint index.
 *
 * `docs/API.md` documents exactly these method/path pairs, and
 * `frontend/src/api/client-contract.test.ts` fails if either side changes
 * without the other — this is the guard that keeps the contract and the
 * implementation in lock-step ("fix the differences before merging").
 */
export const API_ENDPOINTS = {
  listAgents: { method: 'GET', path: '/api/agents' },
  createAgent: { method: 'POST', path: '/api/agents' },
  getAgent: { method: 'GET', path: '/api/agents/{id}' },
  updateAgent: { method: 'PATCH', path: '/api/agents/{id}' },
  deleteAgent: { method: 'DELETE', path: '/api/agents/{id}' },
  listAgentVersions: { method: 'GET', path: '/api/agents/{id}/versions' },
  listConversations: { method: 'GET', path: '/api/conversations' },
  createConversation: { method: 'POST', path: '/api/conversations' },
  listMessages: { method: 'GET', path: '/api/conversations/{id}/messages' },
  sendMessage: { method: 'POST', path: '/api/conversations/{id}/messages' },
  listRuns: { method: 'GET', path: '/api/runs' },
  getRunEvents: { method: 'GET', path: '/api/runs/{id}/events' },
} as const;

export type AgentRuntime = 'native' | 'langgraph' | 'software_team';

export interface Agent {
  id: string;
  name: string;
  goal: string;
  description?: string;
  runtime: AgentRuntime;
  created_at: string;
  updated_at: string;
}

export interface AgentVersion {
  id: string;
  agent_id: string;
  version: number;
  config: Record<string, unknown>;
  created_at: string;
}

export interface Conversation {
  id: string;
  agent_id: string;
  title: string;
  created_at: string;
}

export interface Message {
  id: string;
  conversation_id: string;
  role: 'user' | 'assistant' | 'tool';
  content: string;
  created_at: string;
}

export interface Run {
  id: string;
  agent_id: string;
  status: string;
  created_at: string;
}

export interface RunEvent {
  event_id: string;
  run_id: string;
  sequence: number;
  event_type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface CreateAgentInput {
  name: string;
  goal: string;
  description?: string;
  runtime: AgentRuntime;
}

export interface UpdateAgentInput {
  name?: string;
  goal?: string;
  description?: string;
  runtime?: AgentRuntime;
}

export interface CreateConversationInput {
  agent_id: string;
  title: string;
}

export interface SendMessageInput {
  content: string;
}

/** Error thrown by every client method when the transport fails. */
export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

/**
 * Build the request URL. Endpoint paths already carry the `/api` prefix (they
 * mirror docs/API.md); a path that starts with the base is returned unchanged,
 * otherwise the base is prepended. Never double-prefixes.
 */
function join(path: string): string {
  if (path === '/' || path === '') {
    return API_BASE.endsWith('/') ? API_BASE : `${API_BASE}/`;
  }
  if (path.startsWith(API_BASE)) {
    return path;
  }
  const base = API_BASE.endsWith('/') ? API_BASE.slice(0, -1) : API_BASE;
  const tail = path.startsWith('/') ? path : `/${path}`;
  return `${base}${tail}`;
}

async function request<T>(
  method: string,
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const init: RequestInit = { method, signal, headers: {} };
  if (body !== undefined) {
    init.headers = { 'Content-Type': 'application/json' };
    init.body = JSON.stringify(body);
  }

  let response: Response;
  try {
    response = await fetch(join(path), init);
  } catch (cause) {
    if (cause instanceof Error && cause.name === 'AbortError') {
      throw cause;
    }
    throw new ApiError(0, 'Network request failed');
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const text = await response.text();
  const parsed = text ? safeParse(text) : null;

  if (!response.ok) {
    const detail =
      parsed && typeof parsed === 'object' && 'detail' in parsed
        ? String((parsed as { detail: unknown }).detail)
        : `Request failed with status ${response.status}`;
    throw new ApiError(response.status, detail);
  }

  return parsed as T;
}

function safeParse(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

/** Substitute `{id}` placeholders with real path segments. */
function fill(path: string, params: Record<string, string>): string {
  return path.replace(/\{(\w+)\}/g, (_, key: string) => {
    const value = params[key];
    if (value === undefined) {
      throw new Error(`Missing path parameter "${key}" for ${path}`);
    }
    return encodeURIComponent(value);
  });
}

/**
 * The typed API client. One method per documented endpoint in
 * `docs/API.md`. Components import this object and call it; they never touch
 * the transport themselves.
 */
export const apiClient = {
  listAgents(): Promise<Agent[]> {
    return request<Agent[]>('GET', API_ENDPOINTS.listAgents.path);
  },

  createAgent(input: CreateAgentInput): Promise<Agent> {
    return request<Agent>('POST', API_ENDPOINTS.createAgent.path, input);
  },

  getAgent(id: string): Promise<Agent> {
    return request<Agent>('GET', fill(API_ENDPOINTS.getAgent.path, { id }));
  },

  updateAgent(id: string, input: UpdateAgentInput): Promise<Agent> {
    return request<Agent>(
      'PATCH',
      fill(API_ENDPOINTS.updateAgent.path, { id }),
      input,
    );
  },

  deleteAgent(id: string, signal?: AbortSignal): Promise<void> {
    return request<void>(
      'DELETE',
      fill(API_ENDPOINTS.deleteAgent.path, { id }),
      undefined,
      signal,
    );
  },

  listAgentVersions(id: string): Promise<AgentVersion[]> {
    return request<AgentVersion[]>(
      'GET',
      fill(API_ENDPOINTS.listAgentVersions.path, { id }),
    );
  },

  listConversations(): Promise<Conversation[]> {
    return request<Conversation[]>('GET', API_ENDPOINTS.listConversations.path);
  },

  createConversation(input: CreateConversationInput): Promise<Conversation> {
    return request<Conversation>(
      'POST',
      API_ENDPOINTS.createConversation.path,
      input,
    );
  },

  listMessages(conversationId: string): Promise<Message[]> {
    return request<Message[]>(
      'GET',
      fill(API_ENDPOINTS.listMessages.path, { id: conversationId }),
    );
  },

  sendMessage(conversationId: string, input: SendMessageInput): Promise<Message> {
    return request<Message>(
      'POST',
      fill(API_ENDPOINTS.sendMessage.path, { id: conversationId }),
      input,
    );
  },

  listRuns(): Promise<Run[]> {
    return request<Run[]>('GET', API_ENDPOINTS.listRuns.path);
  },

  getRunEvents(id: string): Promise<RunEvent[]> {
    return request<RunEvent[]>(
      'GET',
      fill(API_ENDPOINTS.getRunEvents.path, { id }),
    );
  },
};

export type ApiClient = typeof apiClient;
