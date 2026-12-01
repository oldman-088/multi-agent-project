import { test, expect, type APIRequestContext, type Page } from '@playwright/test';

/**
 * NEXUS AGENT OS — Core user journey E2E integration tests (aligned with docs/API.md & SPEC.md).
 *
 * Drives the real React/Vite frontend AND the real FastAPI + SQLite WAL backend
 * together across all 8 core MVP journeys with full authentication and zero skips.
 */

const BASE_URL = process.env.PLAYWRIGHT_BASE_URL ?? 'http://127.0.0.1:3000';
const API_BASE = process.env.API_BASE_URL ?? 'http://127.0.0.1:8000';
const OWNER_EMAIL = 'owner@example.com';
// Supplied by playwright.config.ts (generated per run — never a committed credential).
const OWNER_LOGIN = process.env.NEXUS_E2E_OWNER_PASSWORD ?? '';

async function apiJson(
  request: APIRequestContext,
  method: string,
  path: string,
  body?: unknown,
  token?: string,
) {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (token) headers['Authorization'] = `Bearer ${token}`;

  const res = await request.fetch(`${API_BASE}${path}`, {
    method,
    headers,
    ...(body !== undefined ? { data: JSON.stringify(body) } : {}),
  });
  let parsed: unknown = null;
  try {
    parsed = await res.json();
  } catch {
    // non-JSON response
  }
  return { res, ok: res.ok(), status: res.status(), body: parsed };
}

async function ensureAuthenticatedSession(
  page: Page,
  request: APIRequestContext,
): Promise<string> {
  const statusRes = await apiJson(request, 'GET', '/api/auth/status');
  const initialized = Boolean((statusRes.body as { initialized?: boolean } | null)?.initialized);

  const authRes = initialized
    ? await apiJson(request, 'POST', '/api/auth/login', {
        email: OWNER_EMAIL,
        password: OWNER_LOGIN,
      })
    : await apiJson(request, 'POST', '/api/auth/setup', {
        email: OWNER_EMAIL,
        password: OWNER_LOGIN,
      });

  expect(authRes.ok, `Auth bootstrap failed with ${authRes.status}`).toBeTruthy();
  const token = (authRes.body as { token: string }).token;

  const targetUrl = new URL(BASE_URL);
  await page.context().addCookies([
    {
      name: 'nexus_session',
      value: token,
      domain: targetUrl.hostname,
      path: '/',
      httpOnly: true,
      sameSite: 'Lax',
    },
  ]);
  return token;
}

/* -------------------------------------------------------------------------- */
/* Journey 1 — First run: create (or sign in) the owner account + Q5 401 guard*/
/* -------------------------------------------------------------------------- */

test.describe('Journey 1 — First run: owner account creation & auth guard', () => {
  test('rejects unauthenticated API access with 401 and authenticates owner through the UI', async ({
    page,
    request,
  }) => {
    // Security Q5: protected endpoint without credentials must return 401.
    const unauth = await apiJson(request, 'GET', '/api/agents');
    expect(unauth.status).toBe(401);

    const statusRes = await apiJson(request, 'GET', '/api/auth/status');
    const initialized = Boolean((statusRes.body as { initialized?: boolean } | null)?.initialized);

    if (!initialized) {
      await page.goto('/');
      await expect(page.getByTestId('first-run-heading')).toBeVisible();

      await page.getByTestId('email-input').fill(OWNER_EMAIL);
      await page.getByTestId('password-input').fill(OWNER_LOGIN);
      await page.getByTestId('confirm-password-input').fill(OWNER_LOGIN);
      await page.getByTestId('create-account-button').click();
    } else {
      await page.goto('/login');
      await expect(page.getByTestId('login-heading')).toBeVisible();

      await page.getByTestId('email-input').fill(OWNER_EMAIL);
      await page.getByTestId('password-input').fill(OWNER_LOGIN);
      await page.getByTestId('login-button').click();
    }

    await expect(page).toHaveURL(/(^|\/)((dashboard|command-center)\/?)?$/);
    await expect(page.getByTestId('command-center-heading')).toBeVisible();

    const cookies = await page.context().cookies();
    const sessionCookie = cookies.find((c) => /session|token/.test(c.name));
    expect(sessionCookie, 'an auth session cookie should be set').toBeTruthy();

    const { ok, status, body } = await apiJson(
      request,
      'GET',
      '/api/auth/me',
      undefined,
      sessionCookie?.value,
    );
    expect(ok, `GET /api/auth/me returned ${status}`).toBeTruthy();
    expect((body as { email?: string })?.email).toBe(OWNER_EMAIL);
    expect((body as { role?: string })?.role).toBe('owner');
  });
});

/* -------------------------------------------------------------------------- */
/* Journey 2 — Connect a browser device (pairing via the Local Browser Bridge)*/
/* -------------------------------------------------------------------------- */

test.describe('Journey 2 — Connect a browser device (pairing)', () => {
  test('pairs a browser device through the Connection Manager and persists it in the backend', async ({
    page,
    request,
  }) => {
    const token = await ensureAuthenticatedSession(page, request);
    await page.goto('/connections');

    await expect(page.getByTestId('connections-heading')).toBeVisible();
    await expect(page.getByTestId('devices-list')).toBeVisible();

    // The device list is shared with the other journeys and with the second
    // Playwright project, so the device this journey pairs is identified by the
    // id the backend hands back — never by its position in the list.
    const before = await apiJson(
      request,
      'GET',
      '/api/connections/browser/devices',
      undefined,
      token,
    );
    expect(before.ok, `GET /api/connections/browser/devices returned ${before.status}`).toBeTruthy();
    const beforeIds = (Array.isArray(before.body) ? before.body : []).map(
      (device) => (device as { id?: string }).id ?? '',
    );

    await page.getByTestId('start-pairing-button').click();
    const pairing = page.getByTestId('pairing-code-display');
    await expect(pairing).toBeVisible();
    // The display element carries the localized label next to the code, so the
    // code itself is read from its own element (the label would otherwise be
    // submitted as part of the code and refused by the backend).
    const code = (await page.getByTestId('pairing-code-value').textContent())?.trim() ?? '';
    expect(code).toMatch(/^[A-Z0-9]{6,16}$/);

    await page.getByTestId('pairing-code-input').fill(code);
    await page.getByTestId('save-connection-button').click();

    // The wizard appends the new device, so it is the last row.
    const deviceRow = page.getByTestId('device-row').last();
    await expect(deviceRow).toBeVisible();
    await expect(deviceRow).toContainText(/READY|متصل/);

    const { ok, status, body } = await apiJson(
      request,
      'GET',
      '/api/connections/browser/devices',
      undefined,
      token,
    );
    expect(ok, `GET /api/connections/browser/devices returned ${status}`).toBeTruthy();
    const devices = Array.isArray(body) ? body : [];
    const paired = devices.filter(
      (device) => !beforeIds.includes((device as { id?: string }).id ?? ''),
    );
    expect(paired.length, 'exactly one new device must be paired').toBe(1);
    expect((paired[0] as { state?: string }).state).toMatch(/READY|CONNECTED/);
  });
});

/* -------------------------------------------------------------------------- */
/* Journey 3 — Agent CRUD: create an agent                                    */
/* -------------------------------------------------------------------------- */

test.describe('Journey 3 — Agent CRUD', () => {
  test('creates an agent through the UI and persists an immutable version in the backend', async ({
    page,
    request,
  }) => {
    const token = await ensureAuthenticatedSession(page, request);
    await page.goto('/agents');
    await expect(page.getByTestId('agents-heading')).toBeVisible();

    const before = await apiJson(request, 'GET', '/api/agents', undefined, token);
    const beforeAgents = Array.isArray(before.body) ? before.body : [];
    const uniqueName = `Research Agent ${Date.now()}`;

    await page.getByTestId('create-agent-button').click();
    await page.getByTestId('agent-name-input').fill(uniqueName);
    await page.getByTestId('agent-goal-input').fill('Research and summarize topics.');
    await page.getByTestId('agent-runtime-select').selectOption('native');
    await page.getByTestId('save-agent-button').click();

    await expect(
      page.getByTestId('agent-row').filter({ hasText: uniqueName }),
    ).toBeVisible();

    const after = await apiJson(request, 'GET', '/api/agents', undefined, token);
    expect(after.ok).toBeTruthy();
    const afterAgents = Array.isArray(after.body)
      ? (after.body as Array<{ id: string; name: string }>)
      : [];
    expect(afterAgents.length).toBe(beforeAgents.length + 1);

    const agent = afterAgents.find((a) => a.name === uniqueName);
    expect(agent).toBeTruthy();

    const versions = await apiJson(
      request,
      'GET',
      `/api/agents/${agent!.id}/versions`,
      undefined,
      token,
    );
    expect(versions.ok).toBeTruthy();
    expect(Array.isArray(versions.body) && versions.body.length > 0).toBeTruthy();
  });
});

/* -------------------------------------------------------------------------- */
/* Journey 4 — Chat: send message, streaming, tool call, approval, history   */
/* -------------------------------------------------------------------------- */

test.describe('Journey 4 — Chat with streaming, tool call and approval', () => {
  test('sends a message, streams a reply, routes a tool call through approval and keeps history after reload (EN)', async ({
    page,
    request,
  }) => {
    await runChatJourney(page, request, 'en');
  });

  test('sends a message, streams a reply, routes a tool call through approval and keeps history after reload (AR)', async ({
    page,
    request,
  }) => {
    await runChatJourney(page, request, 'ar');
  });
});

async function runChatJourney(
  page: Page,
  request: APIRequestContext,
  lang: 'en' | 'ar',
) {
  const token = await ensureAuthenticatedSession(page, request);

  await page.goto('/chat');
  await page.evaluate((lng) => {
    localStorage.setItem('i18nextLng', lng);
  }, lang);
  await page.reload();

  await expect(page.getByTestId('chat-heading').first()).toBeVisible();

  const prompt =
    lang === 'ar'
      ? 'أرسل رسالة [CALL_APPROVAL_TOOL: ملخص الجلسة]'
      : 'Send a message [CALL_APPROVAL_TOOL: session summary]';

  // The chat conversation ("default") is shared with the earlier runs of this
  // journey and with the second Playwright project, so assistant messages of
  // previous runs are already on screen. The journey therefore waits for a NEW
  // assistant message — the one the runtime writes when it parks on the
  // approval wall — instead of the first one, and only then reads the events
  // of the run it just started.
  const assistantMessages = page.getByTestId('assistant-message');
  const assistantMessagesBefore = await assistantMessages.count();

  await page.getByTestId('message-input').fill(prompt);
  await page.getByTestId('send-button').click();

  await expect
    .poll(async () => await assistantMessages.count(), { timeout: 20_000 })
    .toBeGreaterThan(assistantMessagesBefore);

  const runs = await apiJson(request, 'GET', '/api/runs', undefined, token);
  expect(runs.ok).toBeTruthy();
  const runList = Array.isArray(runs.body) ? (runs.body as Array<{ id: string }>) : [];
  expect(runList.length).toBeGreaterThan(0);
  const latestRun = runList[0]!;

  // The event timeline grows while the run drives, so it is polled instead of
  // being read once: a single read can observe a run that has only recorded
  // its first three events.
  const readEventTypes = async (): Promise<string[]> => {
    const events = await apiJson(
      request,
      'GET',
      `/api/runs/${latestRun.id}/events`,
      undefined,
      token,
    );
    expect(events.ok).toBeTruthy();
    return (
      Array.isArray(events.body) ? (events.body as Array<{ event_type: string }>) : []
    ).map((e) => e.event_type);
  };
  await expect.poll(readEventTypes, { timeout: 20_000 }).toContain('agent.stream');
  const eventTypes = await readEventTypes();
  expect(eventTypes).toContain('run.started');
  expect(eventTypes).toContain('agent.stream');

  const toolCard = page.getByTestId('tool-call-card').first();
  await expect(toolCard).toBeVisible();
  await page.getByTestId('approve-tool-button').first().click();
  await expect(page.getByTestId('tool-result').first()).toBeVisible();

  await page.reload();
  await expect(page.getByTestId('message-input')).toBeVisible();
  await expect(page.getByTestId('assistant-message').first()).toBeVisible();
}

/* -------------------------------------------------------------------------- */
/* Journey 5 — Run timeline / events                                          */
/* -------------------------------------------------------------------------- */

test.describe('Journey 5 — Run timeline', () => {
  test('shows the run timeline from the frontend and monotonic events from the backend', async ({
    page,
    request,
  }) => {
    const token = await ensureAuthenticatedSession(page, request);
    await page.goto('/runs');
    await expect(page.getByTestId('runs-heading')).toBeVisible();

    const latestRun = page.getByTestId('run-row').first();
    await expect(latestRun).toBeVisible();
    // The timeline is opened by the row's "View timeline" button: a real,
    // keyboard-reachable control (SPEC §8.2) instead of a click handler on the
    // non-interactive list item, which axe flags and keyboards cannot reach.
    await latestRun.getByTestId('open-timeline-button').click();

    await expect(page.getByTestId('timeline-list')).toBeVisible();
    await expect(page.getByTestId('timeline-event').first()).toBeVisible();

    const runId = await latestRun.getAttribute('data-run-id');
    expect(runId).toBeTruthy();

    const { ok, status, body } = await apiJson(
      request,
      'GET',
      `/api/runs/${runId}/events`,
      undefined,
      token,
    );
    expect(ok, `GET /api/runs/${runId}/events returned ${status}`).toBeTruthy();
    const events = Array.isArray(body) ? (body as Array<{ sequence: number }>) : [];
    expect(events.length).toBeGreaterThan(0);

    for (let i = 1; i < events.length; i++) {
      expect(events[i]!.sequence).toBeGreaterThan(events[i - 1]!.sequence);
    }
  });
});

/* -------------------------------------------------------------------------- */
/* Journey 6 — Approvals inbox                                                */
/* -------------------------------------------------------------------------- */

test.describe('Journey 6 — Approvals inbox', () => {
  test('approves a pending tool-call approval through the UI and updates backend state', async ({
    page,
    request,
  }) => {
    const token = await ensureAuthenticatedSession(page, request);

    // Seed a pending approval via a Level-0 run calling calculator.
    const agentsRes = await apiJson(request, 'GET', '/api/agents', undefined, token);
    const agents = (agentsRes.body as Array<{ id: string }>) ?? [];
    expect(agents.length).toBeGreaterThan(0);

    const runRes = await apiJson(
      request,
      'POST',
      '/api/runs',
      {
        agent_id: agents[0]!.id,
        prompt: 'Compute [CALL_CALCULATOR: 21 * 2]',
        autonomy_level: 0,
      },
      token,
    );
    expect(runRes.ok).toBeTruthy();

    await page.goto('/approvals');
    await expect(page.getByTestId('approvals-heading')).toBeVisible();

    const pending = page.getByTestId('approval-row').filter({ hasText: 'pending' }).first();
    await expect(pending).toBeVisible();
    const approvalId = await pending.getAttribute('data-approval-id');
    expect(approvalId).toBeTruthy();

    await pending.getByTestId('approve-approval-button').click();
    await expect(page.getByTestId('approval-toast')).toBeVisible();

    const { ok, status, body } = await apiJson(
      request,
      'GET',
      `/api/approvals/${approvalId}`,
      undefined,
      token,
    );
    expect(ok, `GET /api/approvals/${approvalId} returned ${status}`).toBeTruthy();
    expect((body as { status?: string }).status).toBe('approved');
  });
});

/* -------------------------------------------------------------------------- */
/* Journey 7 — Live Browser panel: waiting for user → resume                  */
/* -------------------------------------------------------------------------- */

test.describe('Journey 7 — Live Browser panel (waiting for user → resume)', () => {
  test('shows "This agent needs you" banner and resumes after the human clears it', async ({
    page,
    request,
  }) => {
    const token = await ensureAuthenticatedSession(page, request);

    // Pair a browser device & create an agent bound to that browser connection.
    const startPair = await apiJson(
      request,
      'POST',
      '/api/connections/browser/pair/start',
      {},
      token,
    );
    const code = (startPair.body as { code: string }).code;
    const completePair = await apiJson(
      request,
      'POST',
      '/api/connections/browser/pair/complete',
      { code, device_name: 'Live Takeover Profile', terms_acknowledged: true },
      token,
    );
    const connectionId = (completePair.body as { connection_id: string }).connection_id;

    const agentRes = await apiJson(
      request,
      'POST',
      '/api/agents',
      {
        name: 'Browser Worker',
        goal: 'Operate through browser tab.',
        runtime: 'native',
        connection_id: connectionId,
      },
      token,
    );
    const browserAgentId = (agentRes.body as { id: string }).id;

    // Trigger manual verification wall -> run enters waiting_for_user.
    const runRes = await apiJson(
      request,
      'POST',
      '/api/runs',
      {
        agent_id: browserAgentId,
        prompt: 'Check status [VERIFY_REQUIRED]',
      },
      token,
    );
    expect((runRes.body as { status?: string }).status).toBe('waiting_for_user');

    await page.goto('/runs');
    await expect(page.getByTestId('runs-heading')).toBeVisible();

    const waiting = page
      .getByTestId('run-row')
      .filter({ hasText: 'waiting_for_user' })
      .first();
    await expect(waiting).toBeVisible();
    const runId = await waiting.getAttribute('data-run-id');
    expect(runId).toBeTruthy();

    await waiting.getByTestId('open-live-browser-button').click();
    await expect(page.getByTestId('live-browser-panel')).toBeVisible();
    await expect(page.getByTestId('waiting-for-user-banner')).toContainText(
      /This agent needs you|يحتاج هذا الوكيل إليك/,
    );

    await page.getByTestId('resume-button').click();
    await expect(page.getByTestId('resumed-indicator')).toBeVisible();

    const { ok, status, body } = await apiJson(
      request,
      'GET',
      `/api/runs/${runId}`,
      undefined,
      token,
    );
    expect(ok, `GET /api/runs/${runId} returned ${status}`).toBeTruthy();
    expect((body as { status?: string }).status).toMatch(/completed|resumed|started/);
  });
});

/* -------------------------------------------------------------------------- */
/* Journey 8 — i18n / RTL: Arabic vs English                                  */
/* -------------------------------------------------------------------------- */

test.describe('Journey 8 — i18n and RTL direction', () => {
  test('switches language direction and labels between Arabic (RTL) and English (LTR)', async ({
    page,
    request,
  }) => {
    await ensureAuthenticatedSession(page, request);
    await page.goto('/');
    await page.evaluate(() => localStorage.setItem('i18nextLng', 'ar'));
    await page.reload();

    await expect(page.getByTestId('app-shell')).toBeVisible();
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
    await expect(page.getByTestId('language-switch')).toContainText(/العربية|Arabic/);

    await page.getByTestId('language-switch').click();
    await page.getByTestId('lang-en').click();
    await expect(page.locator('html')).toHaveAttribute('dir', 'ltr');
    await expect(page.getByTestId('command-center-heading')).toBeVisible();
  });
});
