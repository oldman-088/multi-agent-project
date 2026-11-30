import { test, expect } from '@playwright/test';
import {
  apiJson,
  createAgent,
  getRun,
  getRunEvents,
  listAgents,
  listConnections,
  listRuns,
  pairBrowserDevice,
  signIn,
  waitForRunStatus,
  type Agent,
  type Run,
  type RunEvent,
} from './support/journeys';

/**
 * Journey 12 — Run lifecycle & operational controls.
 *
 * `spec_journeys.spec.ts` covers the timeline view (Journey 5) and the Live
 * Browser resume (Journey 7). This journey covers the run-control and safety
 * operations around them:
 *
 *  1. `GET /api/runs` is newest-first, and a completed run exposes the
 *     documented `Run` fields;
 *  2. the UI run timeline renders exactly the REST timeline, event for event;
 *  3. `POST /api/runs/{id}/cancel` stops a run and appends `run.cancelled`;
 *  4. the global emergency stop blocks new runs (`423
 *     emergency_stop_engaged`), is reflected by `/api/health` and by the header
 *     banner, and can be cleared from the UI;
 *  5. after the drill, runs are accepted and complete again.
 */

/**
 * The organization's local runtime connection.
 *
 * A run whose agent has no explicit connection resolves to the *newest enabled*
 * connection of the organization, and the connections journey pairs browser
 * sessions; binding the run agent to the local provider keeps every run in this
 * journey on the deterministic offline responder.
 */
async function localConnectionId(
  request: import('@playwright/test').APIRequestContext,
  token: string,
): Promise<string> {
  const connections = await listConnections(request, token);
  const local = connections.find((connection) => connection.kind === 'local');
  expect(local, 'the owner bootstrap must seed the local runtime connection').toBeTruthy();
  return local!.id;
}

/** An agent pinned to the local provider, unique per call for retry safety. */
async function localAgentFor(
  request: import('@playwright/test').APIRequestContext,
  token: string,
  name: string,
): Promise<Agent> {
  return createAgent(request, token, {
    name: `${name} ${Date.now()}`,
    goal: 'Exercise the run lifecycle on the local provider.',
    connection_id: await localConnectionId(request, token),
  });
}

test.describe('Journey 12 — Run lifecycle & operational controls', () => {
  test('a completed run is listed newest-first and renders the exact same timeline in the UI', async ({
    page,
    request,
  }) => {
    const token = await signIn(page, request);
    const seededAssistant = await listAgents(request, token);
    expect(
      seededAssistant.some((agent) => agent.name === 'Nexus Assistant'),
      'bootstrap must seed the default assistant',
    ).toBe(true);

    // A previous attempt may have been interrupted (CI retries 1) and left a
    // newer run behind; pin the comparison to the run this test creates.
    const previous = await listRuns(request, token);
    const newestBefore = previous[0]?.created_at ?? '';

    const runAgent = await localAgentFor(request, token, 'Timeline Writer');
    const created = await apiJson<Run>(
      request,
      'POST',
      '/api/runs',
      {
        agent_id: runAgent.id,
        prompt: 'Compile the weekly status digest.',
        autonomy_level: 3,
      },
      token,
    );
    expect(created.status, `POST /api/runs returned ${created.status}`).toBe(201);

    const finished = await waitForRunStatus(request, token, created.body.id, ['completed']);
    expect(finished.agent_id).toBe(runAgent.id);
    expect(finished.output_text ?? '').not.toBe('');
    expect(finished.error_message ?? null).toBeNull();

    // Newest-first ordering, as documented for `GET /api/runs`. A retried
    // attempt can leave an equally-new run behind, so the invariant asserted is
    // the documented ordering plus "no older run precedes this one".
    const runs = await listRuns(request, token);
    const position = runs.findIndex((run) => run.id === finished.id);
    expect(position, 'the created run must be listed').toBeGreaterThanOrEqual(0);
    const older = runs.slice(position);
    expect(
      older.every((run) => run.created_at <= finished.created_at),
      'no older run may be listed before this one',
    ).toBe(true);
    const createdSinceBaseline = newestBefore
      ? runs.filter((run) => run.created_at > newestBefore)
      : [];
    expect(
      createdSinceBaseline.every((run) => run.created_at >= finished.created_at),
      'newest-first ordering holds for every run created after the baseline',
    ).toBe(true);

    // The UI timeline renders exactly the REST timeline.
    const events: RunEvent[] = await getRunEvents(request, token, finished.id);
    expect(events.map((event) => event.event_type)).toContain('run.completed');
    for (let index = 1; index < events.length; index += 1) {
      expect(events[index]!.sequence).toBeGreaterThan(events[index - 1]!.sequence);
    }

    await page.goto('/runs');
    await expect(page.getByTestId('app-shell')).toBeVisible();
    await expect(page.getByTestId('runs-heading')).toBeVisible();

    const row = page.getByTestId('run-row').filter({ hasText: finished.id }).first();
    await expect(row).toBeVisible();
    await row.getByTestId('open-timeline-button').click();

    await expect(page.getByTestId('timeline-list')).toBeVisible();
    const rendered = page.getByTestId('timeline-event');
    await expect(rendered).toHaveCount(events.length);
    await expect(rendered.first()).toContainText(`#${events[0]!.sequence}`);
    await expect(rendered.last()).toContainText('run.completed');
  });

  test('cancel stops a run, and a parked run is cancelled by the global kill switch', async ({
    page,
    request,
  }) => {
    const token = await signIn(page, request);

    // The drill owns global state: if a previous attempt was interrupted halfway
    // the stop may still be engaged, and the other Playwright project must never
    // observe this journey's stop. Verify, clear, do the drill, clear again.
    const initial = await apiJson<{ engaged: boolean }>(
      request,
      'GET',
      '/api/system/emergency-stop',
      undefined,
      token,
    );
    expect(initial.ok).toBeTruthy();
    if (initial.body.engaged) {
      const reset = await apiJson<{ engaged: boolean }>(
        request,
        'POST',
        '/api/system/emergency-stop/clear',
        {},
        token,
      );
      expect(reset.body.engaged).toBe(false);
    }

    // ---- 1. Explicit cancellation -----------------------------------------
    // The local provider finishes a run inside the creating request, so a live
    // in-flight window is not deterministic here; cancellation is asserted the
    // way the runtime implements it: the explicit stop path sets `cancelled`
    // and appends `run.cancelled` to the durable timeline (docs/API.md
    // `POST /api/runs/{id}/cancel`).
    const runAgent = await localAgentFor(request, token, 'Ops Reporter');
    const created = await apiJson<Run>(
      request,
      'POST',
      '/api/runs',
      { agent_id: runAgent.id, prompt: 'Summarize the incident report.' },
      token,
    );
    expect(created.status, `POST /api/runs returned ${created.status}`).toBe(201);

    const cancelled = await apiJson<Run>(
      request,
      'POST',
      `/api/runs/${created.body.id}/cancel`,
      {},
      token,
    );
    expect(cancelled.ok, `POST cancel returned ${cancelled.status}`).toBeTruthy();
    expect(cancelled.body.status).toBe('cancelled');

    const cancelEvents = await getRunEvents(request, token, created.body.id);
    expect(cancelEvents.map((event) => event.event_type)).toContain('run.cancelled');
    expect((await getRun(request, token, created.body.id)).status).toBe('cancelled');

    // ---- 2. A run parked on a verification wall is what the kill switch acts on
    const device = await pairBrowserDevice(
      request,
      token,
      `Journey 12 kill switch ${Date.now()}`,
    );
    const bufferAgent = await createAgent(request, token, {
      name: `Kill Switch Worker ${Date.now()}`,
      goal: 'Park on a verification wall so the kill switch has work to cancel.',
      connection_id: device.connectionId,
    });
    const parked = await apiJson<Run>(
      request,
      'POST',
      '/api/runs',
      { agent_id: bufferAgent.id, prompt: 'Wait for the human [VERIFY_REQUIRED]' },
      token,
    );
    expect(parked.status, `POST /api/runs returned ${parked.status}`).toBe(201);
    const parkedRun = await waitForRunStatus(request, token, parked.body.id, [
      'waiting_for_user',
    ]);
    expect(parkedRun.status).toBe('waiting_for_user');
    const parkedEvents = await getRunEvents(request, token, parked.body.id);
    expect(parkedEvents.map((event) => event.event_type)).toContain(
      'browser.waiting_for_user',
    );

    // The Live Browser panel is the human hand-over surface for that run.
    await page.goto('/runs');
    await expect(page.getByTestId('app-shell')).toBeVisible();
    await expect(page.getByTestId('runs-heading')).toBeVisible();
    const waitingRow = page
      .getByTestId('run-row')
      .filter({ hasText: parked.body.id })
      .first();
    await expect(waitingRow).toBeVisible();
    await expect(waitingRow).toContainText('waiting_for_user');
    await waitingRow.getByTestId('open-live-browser-button').click();
    await expect(page.getByTestId('live-browser-panel')).toBeVisible();
    await expect(page.getByTestId('waiting-for-user-banner')).toBeVisible();

    // ---- 3. The global kill switch cancels that active run -----------------
    const engaged = await apiJson<{
      engaged: boolean;
      reason: string;
      cancelled_runs: string[];
    }>(
      request,
      'POST',
      '/api/system/emergency-stop',
      { reason: 'E2E Journey 12 drill' },
      token,
    );
    expect(engaged.ok, `POST emergency-stop returned ${engaged.status}`).toBeTruthy();
    expect(engaged.body.engaged).toBe(true);
    expect(
      engaged.body.cancelled_runs,
      'the kill switch must cancel the parked run',
    ).toContain(parked.body.id);

    const stopped = await getRun(request, token, parked.body.id);
    expect(stopped.status).toBe('cancelled');
    expect(stopped.error_message ?? '').not.toBe('');
    const stoppedEvents = await getRunEvents(request, token, parked.body.id);
    expect(stoppedEvents.map((event) => event.event_type)).toEqual(
      expect.arrayContaining(['emergency_stop.engaged', 'run.cancelled']),
    );

    const blocked = await apiJson<{ detail: string; error?: { code: string } }>(
      request,
      'POST',
      '/api/runs',
      { agent_id: runAgent.id, prompt: 'This must be refused.' },
      token,
    );
    expect(blocked.status, 'a run must be refused while the kill switch is engaged').toBe(
      423,
    );
    expect(blocked.body.error?.code).toBe('emergency_stop_engaged');

    const health = await apiJson<{ status: string; emergency_stop: boolean }>(
      request,
      'GET',
      '/api/health',
    );
    expect(health.body.status).toBe('ok');
    expect(health.body.emergency_stop).toBe(true);

    // ---- 4. The header banner follows the server state, and clears it ------
    await page.goto('/command-center');
    await expect(page.getByTestId('app-shell')).toBeVisible();
    await expect(page.getByTestId('emergency-stop-banner')).toBeVisible();
    await page.getByTestId('emergency-stop-button').click();
    await expect(page.getByTestId('emergency-stop-banner')).toHaveCount(0, {
      timeout: 15_000,
    });

    const cleared = await apiJson<{ engaged: boolean }>(
      request,
      'GET',
      '/api/system/emergency-stop',
      undefined,
      token,
    );
    expect(cleared.body.engaged, 'the header control must clear the kill switch').toBe(
      false,
    );

    // ---- 5. Normal operation is restored ----------------------------------
    const afterClear = await apiJson<Run>(
      request,
      'POST',
      '/api/runs',
      { agent_id: runAgent.id, prompt: 'Resume normal operations.' },
      token,
    );
    expect(afterClear.status, 'runs must be accepted again after the clear').toBe(201);
    const settled = await waitForRunStatus(request, token, afterClear.body.id, [
      'completed',
      'failed',
    ]);
    expect(settled.status).toBe('completed');

    const finalEvents = await getRunEvents(request, token, afterClear.body.id);
    expect(finalEvents.map((event) => event.event_type)).toContain('run.completed');
  });
});
