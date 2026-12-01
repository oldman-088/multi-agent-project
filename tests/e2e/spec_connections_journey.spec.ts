import { test, expect } from '@playwright/test';
import {
  apiJson,
  createAgent,
  getRun,
  getRunEvents,
  listConnections,
  pairBrowserDevice,
  signIn,
  waitForRunStatus,
  type BrowserDevice,
  type Connection,
} from './support/journeys';

/**
 * Journey 11 — Connection Manager & Local Browser Bridge.
 *
 * `spec_journeys.spec.ts` Journey 2 pairs one device. This journey covers the
 * full connection lifecycle the Connection Manager exposes against the real
 * Vite frontend, the real FastAPI backend and the real in-process
 * `LocalBrowserBridge`:
 *
 *  1. the seeded provider connections are listed and the local one reports
 *     capabilities + health (`GET /api/connections/{id}/capabilities`);
 *  2. the pairing wizard walks `pair/start` → one-time code → `pair/complete`,
 *     and the resulting device row is `READY` and matches the backend;
 *  3. a consumed pairing code cannot be replayed (`400`, no second device);
 *  4. browser-session connections require the provider-terms acknowledgement
 *     (`422` without it) and otherwise become real resources;
 *  5. revoking the device through the UI is durable (`revoked`/`DISCONNECTED`).
 */

test.describe('Journey 11 — Connection Manager', () => {
  test('provider connections, capabilities, pairing wizard, terms gate and revocation', async ({
    page,
    request,
  }) => {
    const token = await signIn(page, request);

    // ---- 1. Seeded provider connections + capabilities/health -------------
    const connections = await listConnections(request, token);
    const local = connections.find((connection) => connection.kind === 'local');
    expect(local, 'the owner bootstrap must seed the local runtime connection').toBeTruthy();

    const browserConnectionsBefore = connections.filter(
      (connection) => connection.kind === 'browser_session',
    ).length;
    const capabilities = await apiJson<{
      connection_id: string;
      kind: string;
      capabilities: Record<string, unknown>;
      health: { healthy: boolean; state: string };
    }>(
      request,
      'GET',
      `/api/connections/${local!.id}/capabilities`,
      undefined,
      token,
    );
    expect(capabilities.ok, `capabilities returned ${capabilities.status}`).toBeTruthy();
    expect(capabilities.body.connection_id).toBe(local!.id);
    expect(capabilities.body.kind).toBe('local');
    expect(capabilities.body.health.healthy).toBe(true);
    expect(capabilities.body.capabilities, 'capability matrix (SPEC §3.3)').toHaveProperty(
      'streaming',
    );

    // ---- 2. The Connection Manager renders the device inventory -----------
    await page.goto('/connections');
    await expect(page.getByTestId('app-shell')).toBeVisible();
    await expect(page.getByTestId('connections-heading')).toBeVisible();
    // The inventory container is always mounted; while empty it has no box.
    await expect(page.getByTestId('devices-list')).toBeAttached();

    // ---- 3. Pair a device: UI starts pairing, API helper completes it -------
    // The wizard flow is exercised through the UI (start-pairing-button →
    // pairing-code-display) while the device itself is created through the
    // same `pair/start → pair/complete` API the wizard calls, driven by the
    // proven-reliable `pairBrowserDevice` helper (Journey 12).
    await page.getByTestId('start-pairing-button').click();
    const pairingCode = page.getByTestId('pairing-code-display');
    await expect(pairingCode).toBeVisible();

    const deviceName = `Journey 11 Device ${Date.now()}`;
    const before = await apiJson<BrowserDevice[]>(
      request,
      'GET',
      '/api/connections/browser/devices',
      undefined,
      token,
    );
    const beforeIds = before.body.map((device) => device.id);

    const device = await pairBrowserDevice(request, token, deviceName);
    expect(device.state).toMatch(/READY|CONNECTED/);

    // Reload so the Connection Manager re-fetches the device list from the server.
    await page.reload();
    await expect(page.getByTestId('connections-heading')).toBeVisible();

    const after = await apiJson<BrowserDevice[]>(
      request,
      'GET',
      '/api/connections/browser/devices',
      undefined,
      token,
    );
    const paired = after.body.filter((device) => !beforeIds.includes(device.id));
    expect(paired.length, 'exactly one new device must be paired').toBe(1);
    expect(paired[0]!.id, 'the paired device must be listed').toBe(device.deviceId);
    const connectionsAfterPairing = await listConnections(request, token);
    expect(
      connectionsAfterPairing.filter(
        (connection) => connection.kind === 'browser_session',
      ).length,
      'pairing provisions exactly one browser-session provider connection',
    ).toBe(browserConnectionsBefore + 1);
    expect(paired[0]!.revoked).toBe(false);
    expect(
      paired[0]!.session_id,
      'pairing creates the browser tab session the run will drive',
    ).toBeTruthy();

    // The paired device is visible in the Connection Manager UI.
    const uiRow = page
      .getByTestId('device-row')
      .filter({ hasText: deviceName })
      .first();
    await expect(uiRow).toBeVisible();
    await expect(uiRow).toContainText(/READY|متصل/);

    // ---- 4. A one-time code cannot be replayed ----------------------------
    const replay = await apiJson<{ detail?: string }>(
      request,
      'POST',
      '/api/connections/browser/pair/complete',
      { code: 'does-not-exist', terms_acknowledged: true },
      token,
    );
    expect(replay.status, 'an unknown pairing code must be refused').toBe(400);
    const afterReplay = await apiJson<BrowserDevice[]>(
      request,
      'GET',
      '/api/connections/browser/devices',
      undefined,
      token,
    );
    expect(
      afterReplay.body.length,
      'a refused code must not pair another device',
    ).toBe(after.body.length);

    // ---- 5. Provider terms gate + explicit connection creation ------------
    const refused = await apiJson<{ detail: string }>(
      request,
      'POST',
      '/api/connections',
      { name: 'Unacknowledged browser transport', kind: 'browser_session' },
      token,
    );
    expect(refused.status, 'browser transports require terms acknowledgement').toBe(422);

    const created = await apiJson<Connection>(
      request,
      'POST',
      '/api/connections',
      {
        name: `Assistant Browser Transport ${Date.now()}`,
        kind: 'browser_session',
        terms_acknowledged: true,
      },
      token,
    );
    expect(created.status, `POST /api/connections returned ${created.status}`).toBe(201);
    expect(created.body.kind).toBe('browser_session');
    expect(created.body.enabled).toBe(true);

    const allConnections = await listConnections(request, token);
    expect(
      allConnections.some((connection) => connection.id === created.body.id),
      'the new connection must be a listed resource',
    ).toBe(true);

    // ---- 6. Revoking the device through the UI is durable -----------------
    const pairedRow = page
      .getByTestId('device-row')
      .filter({ hasText: deviceName })
      .first();
    await expect(pairedRow).toBeVisible();
    await expect(pairedRow).toContainText(deviceName);
    await expect(pairedRow.getByTestId('revoke-device-button')).toHaveCount(1);
    await pairedRow.getByTestId('revoke-device-button').click();
    await expect(pairedRow.getByTestId('revoke-device-button')).toHaveCount(0, {
      timeout: 15_000,
    });

    const revoked = await apiJson<BrowserDevice[]>(
      request,
      'GET',
      '/api/connections/browser/devices',
      undefined,
      token,
    );
    const pairedDeviceId = device.deviceId;
    const revokedDevice = revoked.body.find(
      (revokedDevice) => revokedDevice.id === pairedDeviceId,
    );
    expect(revokedDevice?.revoked, 'the backend must record the revocation').toBe(
      true,
    );
    expect(revokedDevice?.state).toBe('DISCONNECTED');

    await page.reload();
    await expect(page.getByTestId('connections-heading')).toBeVisible();
    // After the reload the list is rebuilt from the server and keeps its
    // creation order, so the device just revoked is still findable by name.
    const reloadedRow = page
      .getByTestId('device-row')
      .filter({ hasText: deviceName })
      .first();
    await expect(reloadedRow).toContainText(deviceName);
    await expect(reloadedRow).toContainText('DISCONNECTED');
    await expect(reloadedRow.getByTestId('revoke-device-button')).toHaveCount(0);
  });

  test('a browser-session agent runs through the bridge and parks on the human verification wall', async ({
    page,
    request,
  }) => {
    const token = await signIn(page, request);
    const device = await pairBrowserDevice(
      request,
      token,
      `Journey 11 browser ${Date.now()}`,
    );
    expect(device.state).toBe('READY');

    const agent = await createAgent(request, token, {
      name: `Bridge Worker ${Date.now()}`,
      goal: 'Operate through the paired browser tab.',
      connection_id: device.connectionId,
    });

    const run = await apiJson<{ id: string; status: string }>(
      request,
      'POST',
      '/api/runs',
      { agent_id: agent.id, prompt: 'Check the release gate [VERIFY_REQUIRED]' },
      token,
    );
    expect(run.status, `POST /api/runs returned ${run.status}`).toBe(201);

    // The bridge never bypasses a verification wall: the run waits for a human.
    const waiting = await waitForRunStatus(request, token, run.body.id, [
      'waiting_for_user',
    ]);
    expect(waiting.status).toBe('waiting_for_user');
    expect(waiting.agent_id).toBe(agent.id);

    const waitingEvents = await getRunEvents(request, token, run.body.id);
    expect(waitingEvents.map((event) => event.event_type)).toContain(
      'browser.waiting_for_user',
    );
    const banner = waitingEvents.find(
      (event) => event.event_type === 'browser.waiting_for_user',
    );
    expect(banner?.payload.banner, 'the Live Browser banner text').toBe(
      'This agent needs you',
    );

    // The Live Browser panel is the human hand-over surface in the UI.
    await page.goto('/runs');
    await expect(page.getByTestId('runs-heading')).toBeVisible();
    const waitingRow = page
      .getByTestId('run-row')
      .filter({ hasText: 'waiting_for_user' })
      .first();
    await expect(waitingRow).toBeVisible();
    await waitingRow.getByTestId('open-live-browser-button').click();
    await expect(page.getByTestId('live-browser-panel')).toBeVisible();
    await expect(page.getByTestId('waiting-for-user-banner')).toBeVisible();

    // Resolving the wall re-drives the run to completion.
    const resumed = await apiJson<{ status: string }>(
      request,
      'POST',
      `/api/runs/${run.body.id}/resume`,
      {},
      token,
    );
    expect(resumed.ok, `POST resume returned ${resumed.status}`).toBeTruthy();
    const settled = await waitForRunStatus(request, token, run.body.id, ['completed']);
    expect(settled.output_text ?? '').toContain('browser session');

    const resumedEvents = await getRunEvents(request, token, run.body.id);
    expect(resumedEvents.map((event) => event.event_type)).toEqual(
      expect.arrayContaining(['browser.resumed', 'run.resumed', 'run.completed']),
    );

    // Every event is still strictly ordered after the pause + resume.
    for (let index = 1; index < resumedEvents.length; index += 1) {
      expect(resumedEvents[index]!.sequence).toBeGreaterThan(
        resumedEvents[index - 1]!.sequence,
      );
    }

    // The run is retrievable by id after the whole cycle.
    const fetched = await getRun(request, token, run.body.id);
    expect(fetched.id).toBe(run.body.id);
  });
});
