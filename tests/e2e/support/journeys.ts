/**
 * Shared plumbing for the comprehensive E2E usage journeys in `tests/e2e/`.
 *
 * Everything here speaks the documented contract in `docs/API.md`, in exactly
 * the shape the shipped frontend client (`frontend/src/api/client.ts`) uses:
 *
 *   - `POST /api/auth/setup` | `POST /api/auth/login` → `{ token, user }`;
 *     the token is the same value the backend puts in its HttpOnly
 *     `nexus_session` cookie (docs/API.md §Conventions);
 *   - list endpoints answer a bare JSON array, single resources a JSON object,
 *     `DELETE` answers `204`, errors `{ detail }`;
 *   - `after_sequence` is an exclusive replay cursor on the event timeline.
 *
 * Only `API_BASE_URL` / `PLAYWRIGHT_BASE_URL` (the two variables the CI `e2e`
 * job exports) are ever contacted, so a journey can only reach the approved
 * client/backend surface and never a third-party host.
 *
 * This module is not a `*.spec.ts` file, so Playwright never collects it as a
 * test suite.
 */

import { expect, type APIRequestContext, type Cookie, type Page } from '@playwright/test';

export const API_BASE = process.env.API_BASE_URL ?? 'http://127.0.0.1:8000';
export const FRONTEND_BASE = process.env.PLAYWRIGHT_BASE_URL ?? 'http://127.0.0.1:3000';
export const OWNER_EMAIL = 'owner@example.com';
/** Generated per run by `playwright.config.ts`; never a committed credential. */
export const OWNER_PASSWORD = process.env.NEXUS_E2E_OWNER_PASSWORD ?? '';
export const SESSION_COOKIE_NAME = 'nexus_session';

export interface ApiResult<T = unknown> {
  status: number;
  ok: boolean;
  body: T;
}

/** JSON call against the backend (docs/API.md conventions). */
export async function apiJson<T = unknown>(
  request: APIRequestContext,
  method: 'GET' | 'POST' | 'PATCH' | 'DELETE',
  path: string,
  body?: unknown,
  token?: string,
): Promise<ApiResult<T>> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (token) headers['Authorization'] = `Bearer ${token}`;

  const res = await request.fetch(`${API_BASE}${path}`, {
    method,
    headers,
    ...(body !== undefined ? { data: JSON.stringify(body) } : {}),
  });

  let parsed: unknown = null;
  if (res.status() !== 204) {
    try {
      parsed = await res.json();
    } catch {
      // Non-JSON response (e.g. an HTML error page) — leave it null.
    }
  }
  return { status: res.status(), ok: res.ok(), body: parsed as T };
}

/**
 * Owner session: `POST /api/auth/setup` on the very first run, otherwise
 * `POST /api/auth/login`. The returned token is also the session cookie value.
 */
export async function authenticate(request: APIRequestContext): Promise<string> {
  const status = await apiJson<{ initialized?: boolean }>(request, 'GET', '/api/auth/status');
  expect(status.ok, `GET /api/auth/status returned ${status.status}`).toBeTruthy();
  const initialized = Boolean(status.body?.initialized);

  const auth = await apiJson<{ token: string; user: { role: string } }>(
    request,
    'POST',
    initialized ? '/api/auth/login' : '/api/auth/setup',
    { email: OWNER_EMAIL, password: OWNER_PASSWORD },
  );
  expect(
    auth.ok,
    `${initialized ? 'login' : 'setup'} returned ${auth.status}: ${JSON.stringify(auth.body)}`,
  ).toBeTruthy();
  return auth.body.token;
}

/** Put the owner session on the dev-server origin so the SPA renders signed in. */
export async function signInPage(page: Page, token: string): Promise<void> {
  const target = new URL(FRONTEND_BASE);
  const cookie: Cookie = {
    name: SESSION_COOKIE_NAME,
    value: token,
    domain: target.hostname,
    path: '/',
    httpOnly: true,
    sameSite: 'Lax',
  };
  await page.context().addCookies([cookie]);
}

/** Authenticate the API context and the browser page in one step. */
export async function signIn(
  page: Page,
  request: APIRequestContext,
): Promise<string> {
  const token = await authenticate(request);
  await signInPage(page, token);
  return token;
}

export interface Agent {
  id: string;
  name: string;
  goal: string;
  runtime: string;
  connection_id?: string | null;
  current_version?: number;
  created_at: string;
}

export interface AgentVersion {
  id: string;
  agent_id: string;
  version: number;
  config: Record<string, unknown>;
  created_at: string;
}

export interface Connection {
  id: string;
  name: string;
  kind: string;
  provider_instance: string;
  enabled: boolean;
}

export interface BrowserDevice {
  id: string;
  name: string;
  userscript_version: string;
  state: string;
  revoked: boolean;
  session_id?: string | null;
  connection_id?: string | null;
}

export interface Run {
  id: string;
  agent_id: string;
  agent_version_id?: string | null;
  conversation_id?: string | null;
  status: string;
  output_text?: string | null;
  error_message?: string | null;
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

export interface Message {
  id: string;
  conversation_id: string;
  role: 'user' | 'assistant' | 'tool';
  content: string;
  run_id?: string;
  run_status?: string;
  tool_name?: string;
  pending_approval_id?: string | null;
}

export interface Approval {
  id: string;
  run_id: string;
  agent_id: string;
  tool_name: string;
  status: 'pending' | 'approved' | 'rejected';
  arguments: Record<string, unknown>;
}

export async function listAgents(
  request: APIRequestContext,
  token: string,
): Promise<Agent[]> {
  const res = await apiJson<Agent[]>(request, 'GET', '/api/agents', undefined, token);
  expect(res.ok, `GET /api/agents returned ${res.status}`).toBeTruthy();
  expect(Array.isArray(res.body), 'docs/API.md: lists are bare arrays').toBe(true);
  return res.body;
}

export async function listConnections(
  request: APIRequestContext,
  token: string,
): Promise<Connection[]> {
  const res = await apiJson<Connection[]>(request, 'GET', '/api/connections', undefined, token);
  expect(res.ok, `GET /api/connections returned ${res.status}`).toBeTruthy();
  return Array.isArray(res.body) ? res.body : [];
}

export async function createAgent(
  request: APIRequestContext,
  token: string,
  input: { name: string; goal: string; runtime?: string; connection_id?: string | null },
): Promise<Agent> {
  const created = await apiJson<Agent>(
    request,
    'POST',
    '/api/agents',
    { runtime: 'native', ...input },
    token,
  );
  expect(
    created.status,
    `POST /api/agents returned ${created.status}: ${JSON.stringify(created.body)}`,
  ).toBe(201);
  return created.body;
}

export async function listRuns(
  request: APIRequestContext,
  token: string,
): Promise<Run[]> {
  const res = await apiJson<Run[]>(request, 'GET', '/api/runs', undefined, token);
  expect(res.ok, `GET /api/runs returned ${res.status}`).toBeTruthy();
  expect(Array.isArray(res.body)).toBe(true);
  return res.body;
}

export async function getRun(
  request: APIRequestContext,
  token: string,
  runId: string,
): Promise<Run> {
  const res = await apiJson<Run>(request, 'GET', `/api/runs/${runId}`, undefined, token);
  expect(res.ok, `GET /api/runs/${runId} returned ${res.status}`).toBeTruthy();
  return res.body;
}

export async function getRunEvents(
  request: APIRequestContext,
  token: string,
  runId: string,
  afterSequence = 0,
): Promise<RunEvent[]> {
  const res = await apiJson<RunEvent[]>(
    request,
    'GET',
    `/api/runs/${runId}/events?after_sequence=${afterSequence}`,
    undefined,
    token,
  );
  expect(res.ok, `GET /api/runs/${runId}/events returned ${res.status}`).toBeTruthy();
  return Array.isArray(res.body) ? res.body : [];
}

export async function listMessages(
  request: APIRequestContext,
  token: string,
  conversationId = 'default',
): Promise<Message[]> {
  const res = await apiJson<Message[]>(
    request,
    'GET',
    `/api/conversations/${conversationId}/messages`,
    undefined,
    token,
  );
  expect(
    res.ok,
    `GET /api/conversations/${conversationId}/messages returned ${res.status}`,
  ).toBeTruthy();
  return Array.isArray(res.body) ? res.body : [];
}

export async function listApprovals(
  request: APIRequestContext,
  token: string,
): Promise<Approval[]> {
  const res = await apiJson<Approval[]>(request, 'GET', '/api/approvals', undefined, token);
  expect(res.ok, `GET /api/approvals returned ${res.status}`).toBeTruthy();
  return Array.isArray(res.body) ? res.body : [];
}

/**
 * Poll `GET /api/runs/{id}` until the status is one of `accepted`.
 *
 * The local provider completes runs inside the creating request, but a run that
 * pauses (approval / live-browser) and is resumed by a concurrent actor can take
 * a moment to settle, so every assertion on a settled run goes through here.
 */
export async function waitForRunStatus(
  request: APIRequestContext,
  token: string,
  runId: string,
  accepted: string[],
  timeoutMs = 20_000,
): Promise<Run> {
  const deadline = Date.now() + timeoutMs;
  let last: Run | null = null;
  while (Date.now() < deadline) {
    last = await getRun(request, token, runId);
    if (accepted.includes(last.status)) return last;
    await new Promise((resolve) => setTimeout(resolve, 150));
  }
  expect(
    last?.status,
    `run ${runId} must reach one of ${accepted.join(' / ')}`,
  ).toBeTruthy();
  return last!;
}

/** Strictly increasing `sequence` values (docs/API.md event ordering). */
export function expectStrictlyIncreasingSequences(events: Array<{ sequence: number }>): void {
  expect(events.length).toBeGreaterThan(0);
  for (let index = 1; index < events.length; index += 1) {
    expect(events[index]!.sequence).toBeGreaterThan(events[index - 1]!.sequence);
  }
}

export interface PairedDevice {
  deviceId: string;
  connectionId: string;
  sessionId: string;
  state: string;
}

/**
 * Pair a browser device through `pair/start` + `pair/complete`, exactly like the
 * Connection Manager wizard (docs/API.md §Local Browser Bridge).
 */
export async function pairBrowserDevice(
  request: APIRequestContext,
  token: string,
  deviceName: string,
): Promise<PairedDevice> {
  const started = await apiJson<{ code: string }>(
    request,
    'POST',
    '/api/connections/browser/pair/start',
    {},
    token,
  );
  expect(started.status, `pair/start returned ${started.status}`).toBe(200);
  expect(String(started.body.code).length).toBeGreaterThanOrEqual(6);

  const completed = await apiJson<{
    id: string;
    connection_id: string;
    session_id: string;
    state: string;
  }>(
    request,
    'POST',
    '/api/connections/browser/pair/complete',
    {
      code: started.body.code,
      device_name: deviceName,
      origin: 'http://mock.local',
      provider: 'mock',
      userscript_version: '1.0.0',
      terms_acknowledged: true,
    },
    token,
  );
  expect(
    completed.status,
    `pair/complete returned ${completed.status}: ${JSON.stringify(completed.body)}`,
  ).toBe(201);

  return {
    deviceId: completed.body.id,
    connectionId: completed.body.connection_id,
    sessionId: completed.body.session_id,
    state: completed.body.state,
  };
}
