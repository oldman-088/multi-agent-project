/**
 * Typed API client — the ONLY place in the frontend that performs network
 * requests.
 *
 * Every component consumes this module and nothing else for data. Pages never
 * call `fetch` / `XMLHttpRequest` / any transport directly, so the contract in
 * `docs/API.md` has exactly one implementation to keep in sync.
 *
 * All URLs are relative (`/api/...`) per AGENTS.md §6: the frontend never
 * hard-codes loopback hosts or ports. The Vite dev server proxies `/api` and
 * `/ws` to the backend.
 */

import type { TranslationKey } from '../i18n/translations';

/** Base path for every endpoint. Overridable for tests / non-standard hosts. */
export const API_BASE = '/api';

/**
 * Machine-readable endpoint index.
 *
 * `docs/API.md` documents exactly these method/path pairs, and
 * `frontend/src/api/client-contract.test.ts` fails if either side changes
 * without the other.
 */
export const API_ENDPOINTS = {
  getHealth: { method: 'GET', path: '/api/health' },
  getAuthStatus: { method: 'GET', path: '/api/auth/status' },
  setupOwner: { method: 'POST', path: '/api/auth/setup' },
  login: { method: 'POST', path: '/api/auth/login' },
  logout: { method: 'POST', path: '/api/auth/logout' },
  getAuthMe: { method: 'GET', path: '/api/auth/me' },
  listAgents: { method: 'GET', path: '/api/agents' },
  createAgent: { method: 'POST', path: '/api/agents' },
  getAgent: { method: 'GET', path: '/api/agents/{id}' },
  updateAgent: { method: 'PATCH', path: '/api/agents/{id}' },
  deleteAgent: { method: 'DELETE', path: '/api/agents/{id}' },
  listAgentVersions: { method: 'GET', path: '/api/agents/{id}/versions' },
  listConnections: { method: 'GET', path: '/api/connections' },
  createConnection: { method: 'POST', path: '/api/connections' },
  listBrowserDevices: { method: 'GET', path: '/api/connections/browser/devices' },
  startBrowserPairing: { method: 'POST', path: '/api/connections/browser/pair/start' },
  completeBrowserPairing: { method: 'POST', path: '/api/connections/browser/pair/complete' },
  revokeBrowserDevice: { method: 'POST', path: '/api/connections/browser/devices/{id}/revoke' },
  listConversations: { method: 'GET', path: '/api/conversations' },
  createConversation: { method: 'POST', path: '/api/conversations' },
  listMessages: { method: 'GET', path: '/api/conversations/{id}/messages' },
  sendMessage: { method: 'POST', path: '/api/conversations/{id}/messages' },
  listRuns: { method: 'GET', path: '/api/runs' },
  createRun: { method: 'POST', path: '/api/runs' },
  getRun: { method: 'GET', path: '/api/runs/{id}' },
  getRunEvents: { method: 'GET', path: '/api/runs/{id}/events' },
  cancelRun: { method: 'POST', path: '/api/runs/{id}/cancel' },
  resumeRun: { method: 'POST', path: '/api/runs/{id}/resume' },
  listApprovals: { method: 'GET', path: '/api/approvals' },
  getApproval: { method: 'GET', path: '/api/approvals/{id}' },
  decideApproval: { method: 'POST', path: '/api/approvals/{id}/decide' },
  getEmergencyStop: { method: 'GET', path: '/api/system/emergency-stop' },
  engageEmergencyStop: { method: 'POST', path: '/api/system/emergency-stop' },
  clearEmergencyStop: { method: 'POST', path: '/api/system/emergency-stop/clear' },
} as const;

export type AgentRuntime = 'native' | 'langgraph' | 'software_team';
export type UserRole = 'owner' | 'admin' | 'member' | 'viewer';

export interface HealthStatus {
  status: string;
  database: string;
  bridge: string;
  emergency_stop: boolean;
}

export interface AuthStatus {
  initialized: boolean;
}

export interface AuthUser {
  id: string;
  email: string;
  role: UserRole;
  organization_id: string;
}

export interface AuthSessionResponse {
  token: string;
  user: AuthUser;
}

export interface SetupOwnerInput {
  email: string;
  password: string;
  organization_name?: string;
}

export interface LoginInput {
  email: string;
  password: string;
}

export interface Agent {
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

export interface AgentVersion {
  id: string;
  agent_id: string;
  version: number;
  config: Record<string, unknown>;
  created_at: string;
}

export interface ConnectionSummary {
  id: string;
  name: string;
  kind: 'browser_session' | 'local' | 'api' | 'mcp' | 'cli' | 'custom';
  provider_instance: string;
  enabled: boolean;
  fallback_connection_id?: string | null;
  terms_acknowledged_at?: string | null;
  created_at: string;
}

export interface CreateConnectionInput {
  name: string;
  kind: ConnectionSummary['kind'];
  provider_instance?: string;
  enabled?: boolean;
  credential_ref?: string;
  terms_acknowledged?: boolean;
}

export interface PairingChallengeResponse {
  code: string;
  expires_in: number;
}

export interface CompletePairingInput {
  code: string;
  device_name?: string;
  origin?: string;
  userscript_version?: string;
  provider?: string;
  terms_acknowledged?: boolean;
}

export interface BrowserDevice {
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
  run_id?: string;
  run_status?: string;
  tool_name?: string;
  pending_approval_id?: string | null;
  created_at: string;
}

export interface Run {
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

export interface CreateRunInput {
  agent_id: string;
  prompt: string;
  conversation_id?: string;
  autonomy_level?: number;
}

export interface RunEvent {
  event_id: string;
  run_id: string;
  sequence: number;
  event_type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface Approval {
  id: string;
  run_id: string;
  agent_id: string;
  tool_name: string;
  action_type: string;
  arguments: Record<string, unknown>;
  status: 'pending' | 'approved' | 'rejected';
  decided_by?: string | null;
  reason?: string | null;
  decided_at?: string | null;
  created_at: string;
}

export interface ApprovalDecisionInput {
  decision: 'approved' | 'rejected';
  reason?: string;
}

export interface EmergencyStopState {
  engaged: boolean;
  reason: string | null;
  cancelled_runs?: string[];
}

export interface CreateAgentInput {
  name: string;
  goal: string;
  description?: string;
  runtime: AgentRuntime;
  connection_id?: string | null;
  autonomy_level?: number | null;
}

export interface UpdateAgentInput {
  name?: string;
  goal?: string;
  description?: string;
  runtime?: AgentRuntime;
  connection_id?: string | null;
  autonomy_level?: number | null;
}

export interface CreateConversationInput {
  agent_id: string;
  title: string;
}

export interface SendMessageInput {
  content: string;
  autonomy_level?: number;
}

/** Error thrown by every client method when the transport fails. */
export class ApiError extends Error {
  readonly status: number;

  /**
   * Set when the message is copy the client generated itself (`errorNetwork`
   * today): it is interface text, so the UI resolves it through the catalogue of
   * the active locale — see `useApiErrorCopy` in `error-copy.ts` (SPEC §8.2).
   * Left `undefined` for a `detail` the backend returned, which is data and is
   * therefore rendered verbatim in every locale.
   */
  readonly translationKey?: TranslationKey;

  constructor(status: number, message: string, translationKey?: TranslationKey) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.translationKey = translationKey;
  }
}

let bearerToken: string | null = null;

export function setClientAuthToken(token: string | null): void {
  bearerToken = token;
}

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
  const headers: Record<string, string> = {};
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }
  if (bearerToken) {
    headers['Authorization'] = `Bearer ${bearerToken}`;
  }
  const init: RequestInit = { method, signal, headers };
  if (body !== undefined) {
    init.body = JSON.stringify(body);
  }

  let response: Response;
  try {
    response = await fetch(join(path), init);
  } catch (cause) {
    if (cause instanceof Error && cause.name === 'AbortError') {
      throw cause;
    }
    // The literal below is the diagnostic string (logs, `Error.message`); the UI
    // renders `errorNetwork` from the active catalogue instead, so a transport
    // failure is never shown as untranslated English (SPEC §8.2).
    // i18n-audit: allow transport diagnostic paired with translationKey 'errorNetwork'
    throw new ApiError(0, 'Network request failed', 'errorNetwork');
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

function fill(path: string, params: Record<string, string>): string {
  return path.replace(/\{(\w+)\}/g, (_, key: string) => {
    const value = params[key];
    if (value === undefined) {
      throw new Error(`Missing path parameter "${key}" for ${path}`);
    }
    return encodeURIComponent(value);
  });
}

export const apiClient = {
  getHealth(): Promise<HealthStatus> {
    return request<HealthStatus>('GET', API_ENDPOINTS.getHealth.path);
  },

  getAuthStatus(): Promise<AuthStatus> {
    return request<AuthStatus>('GET', API_ENDPOINTS.getAuthStatus.path);
  },

  async setupOwner(input: SetupOwnerInput): Promise<AuthSessionResponse> {
    const res = await request<AuthSessionResponse>('POST', API_ENDPOINTS.setupOwner.path, input);
    if (res.token) setClientAuthToken(res.token);
    return res;
  },

  async login(input: LoginInput): Promise<AuthSessionResponse> {
    const res = await request<AuthSessionResponse>('POST', API_ENDPOINTS.login.path, input);
    if (res.token) setClientAuthToken(res.token);
    return res;
  },

  async logout(): Promise<void> {
    await request<void>('POST', API_ENDPOINTS.logout.path);
    setClientAuthToken(null);
  },

  getAuthMe(): Promise<AuthUser> {
    return request<AuthUser>('GET', API_ENDPOINTS.getAuthMe.path);
  },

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
    return request<Agent>('PATCH', fill(API_ENDPOINTS.updateAgent.path, { id }), input);
  },

  deleteAgent(id: string, signal?: AbortSignal): Promise<void> {
    return request<void>('DELETE', fill(API_ENDPOINTS.deleteAgent.path, { id }), undefined, signal);
  },

  listAgentVersions(id: string): Promise<AgentVersion[]> {
    return request<AgentVersion[]>('GET', fill(API_ENDPOINTS.listAgentVersions.path, { id }));
  },

  listConnections(): Promise<ConnectionSummary[]> {
    return request<ConnectionSummary[]>('GET', API_ENDPOINTS.listConnections.path);
  },

  createConnection(input: CreateConnectionInput): Promise<ConnectionSummary> {
    return request<ConnectionSummary>('POST', API_ENDPOINTS.createConnection.path, input);
  },

  listBrowserDevices(): Promise<BrowserDevice[]> {
    return request<BrowserDevice[]>('GET', API_ENDPOINTS.listBrowserDevices.path);
  },

  startBrowserPairing(): Promise<PairingChallengeResponse> {
    return request<PairingChallengeResponse>('POST', API_ENDPOINTS.startBrowserPairing.path, {});
  },

  completeBrowserPairing(input: CompletePairingInput): Promise<BrowserDevice> {
    return request<BrowserDevice>('POST', API_ENDPOINTS.completeBrowserPairing.path, input);
  },

  revokeBrowserDevice(id: string): Promise<BrowserDevice> {
    return request<BrowserDevice>(
      'POST',
      fill(API_ENDPOINTS.revokeBrowserDevice.path, { id }),
      {},
    );
  },

  listConversations(): Promise<Conversation[]> {
    return request<Conversation[]>('GET', API_ENDPOINTS.listConversations.path);
  },

  createConversation(input: CreateConversationInput): Promise<Conversation> {
    return request<Conversation>('POST', API_ENDPOINTS.createConversation.path, input);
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

  createRun(input: CreateRunInput): Promise<Run> {
    return request<Run>('POST', API_ENDPOINTS.createRun.path, input);
  },

  getRun(id: string): Promise<Run> {
    return request<Run>('GET', fill(API_ENDPOINTS.getRun.path, { id }));
  },

  getRunEvents(id: string): Promise<RunEvent[]> {
    return request<RunEvent[]>('GET', fill(API_ENDPOINTS.getRunEvents.path, { id }));
  },

  cancelRun(id: string): Promise<Run> {
    return request<Run>('POST', fill(API_ENDPOINTS.cancelRun.path, { id }), {});
  },

  resumeRun(id: string): Promise<Run> {
    return request<Run>('POST', fill(API_ENDPOINTS.resumeRun.path, { id }), {});
  },

  listApprovals(): Promise<Approval[]> {
    return request<Approval[]>('GET', API_ENDPOINTS.listApprovals.path);
  },

  getApproval(id: string): Promise<Approval> {
    return request<Approval>('GET', fill(API_ENDPOINTS.getApproval.path, { id }));
  },

  decideApproval(id: string, input: ApprovalDecisionInput): Promise<Approval> {
    return request<Approval>('POST', fill(API_ENDPOINTS.decideApproval.path, { id }), input);
  },

  getEmergencyStop(): Promise<EmergencyStopState> {
    return request<EmergencyStopState>('GET', API_ENDPOINTS.getEmergencyStop.path);
  },

  engageEmergencyStop(reason?: string): Promise<EmergencyStopState> {
    return request<EmergencyStopState>('POST', API_ENDPOINTS.engageEmergencyStop.path, {
      // i18n-audit: allow audit-trail payload stored on the run record, never rendered as UI copy
      reason: reason ?? 'Owner activated emergency stop',
    });
  },

  clearEmergencyStop(): Promise<EmergencyStopState> {
    return request<EmergencyStopState>('POST', API_ENDPOINTS.clearEmergencyStop.path, {});
  },
};

export type ApiClient = typeof apiClient;
