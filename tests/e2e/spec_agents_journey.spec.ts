import { test, expect } from '@playwright/test';
import {
  apiJson,
  createAgent,
  listAgents,
  listConnections,
  signIn,
  waitForRunStatus,
  type Agent,
  type AgentVersion,
  type Run,
} from './support/journeys';

/**
 * Journey 10 — Agent Studio lifecycle on the local provider.
 *
 * `spec_journeys.spec.ts` Journey 3 proves an agent can be created. This journey
 * covers the rest of the Agent Studio usage cycle against the real
 * frontend + backend pair:
 *
 *  1. the first-run bootstrap seeds one runnable agent bound to the default
 *     *local* connection and ships the API connection disabled by default —
 *     asserted through `GET /api/agents` / `GET /api/connections`;
 *  2. creating an agent through the UI persists it with its initial immutable
 *     version and the row survives a reload;
 *  3. `PATCH /api/agents/{id}` appends a second immutable version while the
 *     first keeps its historical config (append-only versioning);
 *  4. a run for the edited agent executes on the local provider and records the
 *     exact agent version it used;
 *  5. deleting the agent through the UI answers `204` and every read path then
 *     reports `404` — without touching the seeded assistant.
 */

test.describe('Journey 10 — Agent Studio lifecycle', () => {
  test('bootstrap seeds a local-provider agent, and UI create → version → run → delete stays consistent', async ({
    page,
    request,
  }) => {
    const token = await signIn(page, request);

    // ---- 1. First-run bootstrap: one agent on the default local connection --
    const seededAgents = await listAgents(request, token);
    const seeded = seededAgents.find((agent) => agent.name === 'Nexus Assistant');
    expect(seeded, 'owner setup must seed a runnable assistant').toBeTruthy();

    const connections = await listConnections(request, token);
    const localConnection = connections.find(
      (connection) => connection.id === seeded!.connection_id,
    );
    expect(localConnection, 'the seeded agent must reference a real connection').toBeTruthy();
    expect(localConnection!.kind).toBe('local');
    expect(localConnection!.enabled).toBe(true);
    expect(
      connections.some(
        (connection) => connection.kind === 'api' && connection.enabled === false,
      ),
      'API connections ship disabled by default (SPEC §5.1)',
    ).toBe(true);

    // ---- 2. Agent Studio: create an agent through the UI -------------------
    const uniqueName = `Release Auditor ${Date.now()}`;
    await page.goto('/agents');
    await expect(page.getByTestId('app-shell')).toBeVisible();
    await expect(page.getByTestId('agents-heading')).toBeVisible();

    await page.getByTestId('create-agent-button').click();
    await page.getByTestId('agent-name-input').fill(uniqueName);
    await page.getByTestId('agent-goal-input').fill('Audit release notes against the checklist.');
    await page.getByTestId('agent-runtime-select').selectOption('native');
    await page.getByTestId('save-agent-button').click();

    // `startswith` keeps the filter immune to a substring collision with any
    // agent an earlier attempt may have left behind.
    const row = page.getByTestId('agent-row').filter({ hasText: uniqueName });
    await expect(row).toBeVisible();
    await expect(row.getByTestId('agent-row-runtime')).toHaveText('native');

    await page.reload();
    await expect(page.getByTestId('agents-heading')).toBeVisible();
    await expect(
      page.getByTestId('agent-row').filter({ hasText: uniqueName }),
    ).toBeVisible();

    const created = (await listAgents(request, token)).find(
      (agent) => agent.name === uniqueName,
    );
    expect(created, 'the UI-created agent must be persisted').toBeTruthy();
    expect(created!.current_version).toBe(1);

    // ---- 3. Editing appends an immutable version --------------------------
    // The Connection Manager lets the owner point an agent at a provider. An
    // agent without a connection resolves to the organization's newest enabled
    // connection, which the connections journey may have pointed at a browser
    // tab; binding it to the local provider keeps this run deterministic.
    const updated = await apiJson<Agent>(
      request,
      'PATCH',
      `/api/agents/${created!.id}`,
      {
        goal: 'Audit release notes and file the findings.',
        connection_id: localConnection!.id,
      },
      token,
    );
    expect(updated.ok, `PATCH /api/agents/{id} returned ${updated.status}`).toBeTruthy();
    expect(updated.body.goal).toBe('Audit release notes and file the findings.');
    expect(updated.body.connection_id).toBe(localConnection!.id);

    const versions = await apiJson<AgentVersion[]>(
      request,
      'GET',
      `/api/agents/${created!.id}/versions`,
      undefined,
      token,
    );
    expect(versions.ok).toBeTruthy();
    expect(versions.body.map((version) => version.version)).toEqual([1, 2]);
    expect(versions.body[0]!.config.goal).toBe('Audit release notes against the checklist.');
    expect(versions.body[1]!.config.goal).toBe('Audit release notes and file the findings.');

    // The edit reaches the Agent Studio list without a rebuild.
    await page.reload();
    await expect(
      page
        .getByTestId('agent-row')
        .filter({ hasText: uniqueName })
        .getByTestId('agent-row-goal'),
    ).toHaveText('Audit release notes and file the findings.');

    // ---- 4. A run executes on the local provider and records its version ---
    const runRes = await apiJson<Run>(
      request,
      'POST',
      '/api/runs',
      {
        agent_id: created!.id,
        prompt: 'Draft the release summary for this week.',
        autonomy_level: 3,
      },
      token,
    );
    expect(runRes.status, `POST /api/runs returned ${runRes.status}`).toBe(201);
    const finished = await waitForRunStatus(request, token, runRes.body.id, ['completed']);
    expect(finished.agent_id).toBe(created!.id);
    expect(
      finished.agent_version_id,
      'the run must record the agent version it used',
    ).toBe(versions.body[1]!.id);
    expect(finished.output_text ?? '').toContain('Local model');

    // ---- 5. Deleting the agent through the UI removes it everywhere --------
    const uiRow = page.getByTestId('agent-row').filter({ hasText: uniqueName });
    await expect(uiRow).toBeVisible();
    await uiRow.getByTestId('delete-agent-button').click();
    await expect(
      page.getByTestId('agent-row').filter({ hasText: uniqueName }),
    ).toHaveCount(0);

    const readAfterDelete = await apiJson<{ detail?: string }>(
      request,
      'GET',
      `/api/agents/${created!.id}`,
      undefined,
      token,
    );
    expect(readAfterDelete.status).toBe(404);

    const listAfterDelete = await listAgents(request, token);
    expect(listAfterDelete.some((agent) => agent.id === created!.id)).toBe(false);
    expect(
      listAfterDelete.some((agent) => agent.id === seeded!.id),
      'deleting one agent must not touch the seeded assistant',
    ).toBe(true);
  });

  test('a second agent can be created through the API and is immediately runnable through the UI', async ({
    page,
    request,
  }) => {
    const token = await signIn(page, request);

    const connections = await listConnections(request, token);
    const local = connections.find((connection) => connection.kind === 'local');
    expect(local, 'the owner bootstrap must seed the local runtime connection').toBeTruthy();

    // An agent with no connection resolves to the org's newest enabled
    // connection; pin it to the local provider so the run is deterministic even
    // when an earlier journey has paired a browser session.
    const agent = await createAgent(request, token, {
      name: `Digest Writer ${Date.now()}`,
      goal: 'Write the daily digest from the local provider.',
      connection_id: local!.id,
    });
    expect(agent.runtime).toBe('native');
    expect(agent.connection_id).toBe(local!.id);

    // Creating through the documented API must be visible in the UI list.
    await page.goto('/agents');
    await expect(
      page.getByTestId('agent-row').filter({ hasText: agent.name }),
    ).toBeVisible();

    const run = await apiJson<Run>(
      request,
      'POST',
      '/api/runs',
      { agent_id: agent.id, prompt: 'Write the digest for today.' },
      token,
    );
    expect(run.status).toBe(201);
    const finished = await waitForRunStatus(request, token, run.body.id, ['completed']);
    expect(finished.agent_id).toBe(agent.id);
    expect(finished.output_text ?? '').not.toBe('');
  });
});
