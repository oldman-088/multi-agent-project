import { readFile } from 'node:fs/promises';
import { expect, test, type APIRequestContext } from '@playwright/test';

const API_BASE = process.env.API_BASE_URL ?? 'http://127.0.0.1:8000';
const OWNER_EMAIL = 'owner@example.com';
const OWNER_PASSWORD = process.env.NEXUS_E2E_OWNER_PASSWORD ?? '';

async function api(
  request: APIRequestContext,
  method: string,
  path: string,
  token?: string,
  body?: unknown,
) {
  const response = await request.fetch(`${API_BASE}${path}`, {
    method,
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
    },
    ...(body === undefined ? {} : { data: JSON.stringify(body) }),
  });
  return { response, body: response.status() === 204 ? null : await response.json() };
}

test('local browser bridge pairing, run action, userscript delivery, and run events', async ({
  page,
  request,
}) => {
  const status = await api(request, 'GET', '/api/auth/status');
  const initialized = Boolean((status.body as { initialized?: boolean }).initialized);
  const auth = await api(
    request,
    'POST',
    initialized ? '/api/auth/login' : '/api/auth/setup',
    undefined,
    { email: OWNER_EMAIL, password: OWNER_PASSWORD },
  );
  expect(auth.response.ok()).toBeTruthy();
  const token = (auth.body as { token: string }).token;

  // Pairing is a one-time code exchange; the secret credential is deliberately
  // never returned by the API and is not needed by this local integration test.
  const started = await api(request, 'POST', '/api/connections/browser/pair/start', token, {});
  expect(started.response.status()).toBe(200);
  const code = (started.body as { code: string }).code;
  const paired = await api(request, 'POST', '/api/connections/browser/pair/complete', token, {
    code,
    device_name: `E2E browser ${Date.now()}`,
    origin: 'http://mock.local',
    provider: 'mock',
    userscript_version: '1.0.0',
    terms_acknowledged: true,
  });
  expect(paired.response.status()).toBe(201);
  const device = paired.body as { id: string; connection_id: string; state: string };
  expect(device.id).toMatch(/^dev_/);
  expect(device.connection_id).toBeTruthy();

  const deviceList = await api(request, 'GET', '/api/connections/browser/devices', token);
  expect(deviceList.response.ok()).toBeTruthy();
  expect((deviceList.body as Array<{ id: string }>).some((item) => item.id === device.id)).toBe(true);

  const agentResult = await api(request, 'POST', '/api/agents', token, {
    name: `Bridge E2E ${Date.now()}`,
    goal: 'Respond using the local mock provider.',
    runtime: 'native',
    connection_id: device.connection_id,
  });
  expect(agentResult.response.status()).toBe(201);
  const agentId = (agentResult.body as { id: string }).id;

  // The local bridge's deterministic mock provider executes the run without
  // calling an external AI service. This run exercises action generation via
  // the paired browser-session connection.
  const runResult = await api(request, 'POST', '/api/runs', token, {
    agent_id: agentId,
    prompt: 'Reply through the browser bridge: [CALL_APPROVAL_TOOL: bridge smoke test]',
  });
  expect(runResult.response.status()).toBe(201);
  const runId = (runResult.body as { id: string }).id;

  // Exercise the checked-in userscript against a controlled WebSocket peer: a
  // bridge SEND_MESSAGE frame must reach the provider input and dispatch input.
  await page.setContent('<textarea id="prompt-textarea"></textarea>');
  await page.evaluate(() => {
    const delivered: string[] = [];
    let inputEvents = 0;
    document.querySelector('#prompt-textarea')!.addEventListener('input', () => { inputEvents += 1; });
    class FakeSocket extends EventTarget {
      static instance: FakeSocket;
      sent: string[] = [];
      constructor(_url: string) {
        super();
        FakeSocket.instance = this;
        queueMicrotask(() => this.dispatchEvent(new Event('open')));
      }
      send(data: string) { this.sent.push(data); }
    }
    Object.assign(window, { WebSocket: FakeSocket });
    Object.assign(window, {
      GM_getValue: (key: string, fallback = '') => ({ nexus_device_token: 'test-device-token', nexus_device_id: 'test-device' } as Record<string, string>)[key] ?? fallback,
      GM_setValue: () => undefined,
      __deliverBridgeFrame: (frame: object) => {
        delivered.push(JSON.stringify(frame));
        FakeSocket.instance.dispatchEvent(new MessageEvent('message', { data: JSON.stringify(frame) }));
      },
      __bridgeSent: () => FakeSocket.instance.sent,
      __delivered: delivered,
      __inputEvents: () => inputEvents,
    });
  });
  const userscript = await readFile('integrations/userscript/nexus_bridge.user.js', 'utf8');
  await page.addScriptTag({ content: userscript });
  await page.evaluate(() => {
    (window as unknown as { __deliverBridgeFrame: (frame: object) => void }).__deliverBridgeFrame({
      type: 'SEND_MESSAGE', request_id: 'e2e-action', selector: '#prompt-textarea', prompt: 'mock provider action',
    });
  });
  await expect(page.locator('#prompt-textarea')).toHaveValue('mock provider action');
  expect(await page.evaluate(() =>
    (window as unknown as { __inputEvents: () => number }).__inputEvents(),
  )).toBe(1);
  const heartbeat = await page.evaluate(() =>
    (window as unknown as { __bridgeSent: () => string[] }).__bridgeSent(),
  );
  expect(JSON.parse(heartbeat[0]!).type).toBe('HEARTBEAT');

  const events = await api(request, 'GET', `/api/runs/${runId}/events`, token);
  expect(events.response.ok()).toBeTruthy();
  const eventTypes = (events.body as Array<{ event_type: string }>).map((event) => event.event_type);
  expect(eventTypes).toContain('run.started');
  expect(eventTypes.some((type) => type.startsWith('agent.'))).toBe(true);
});
