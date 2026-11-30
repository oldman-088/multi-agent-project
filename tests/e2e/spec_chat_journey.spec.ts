import { test, expect } from '@playwright/test';
import {
  apiJson,
  getRun,
  getRunEvents,
  listApprovals,
  listMessages,
  signIn,
  waitForRunStatus,
  type Message,
  type RunEvent,
} from './support/journeys';

/**
 * Journey 9 — Comprehensive chat session cycle.
 *
 * `spec_journeys.spec.ts` Journey 4 covers the approval happy path. This journey
 * covers the whole session lifecycle an operator goes through on `/chat`, with
 * the real Vite frontend + FastAPI backend and the default *local* provider
 * (`LocalOllamaConnection`, the deterministic offline responder — no
 * third-party network call is made):
 *
 *  1. the page loads the persisted first-run conversation through the
 *     documented `GET /api/conversations/default/messages` contract;
 *  2. a plain message runs to completion, the reply is persisted server-side,
 *     and the transcript survives a full browser reload;
 *  3. a tool-requesting message pauses the run in `awaiting_approval`, the
 *     inline approval card resolves it through the UI, the tool observation is
 *     appended to the conversation, and the run completes;
 *  4. the run timeline is strictly monotonic and replayable through the
 *     exclusive `after_sequence` cursor;
 *  5. the same conversation renders in Arabic (RTL) and English (LTR).
 */

/**
 * Send one message through the composer and return the documented `201` body of
 * `POST /api/conversations/{id}/messages` (the browser's own request — the UI
 * path, not a side channel).
 */
async function sendViaComposer(
  page: import('@playwright/test').Page,
  content: string,
): Promise<{ run_id?: string; run_status?: string; pending_approval_id?: string | null }> {
  const input = page.getByTestId('message-input');
  await expect(input).toBeVisible();
  await input.fill(content);
  const [response] = await Promise.all([
    page.waitForResponse(
      (res) =>
        res.request().method() === 'POST' &&
        /\/api\/conversations\/[^/]+\/messages$/.test(new URL(res.url()).pathname),
    ),
    page.getByTestId('send-button').click(),
  ]);
  expect(response.status(), 'the composer must POST a message').toBe(201);
  return (await response.json()) as {
    run_id?: string;
    run_status?: string;
    pending_approval_id?: string | null;
  };
}

test.describe('Journey 9 — Comprehensive chat session cycle', () => {
  test('chat loads, replies, survives a reload, and completes a UI-approved tool call', async ({
    page,
    request,
  }) => {
    const token = await signIn(page, request);
    const before = await listMessages(request, token);

    // ---- 1. The chat surface renders with server state ---------------------
    await page.goto('/chat');
    await expect(page.getByTestId('app-shell')).toBeVisible();
    await expect(page.getByTestId('chat-heading')).toBeVisible();
    // An empty <ul> renders with no box at all, so "visible" would be the wrong
    // contract here; the transcript container must be mounted and wired to the
    // labelled empty state until the first message arrives.
    await expect(page.getByTestId('message-list')).toBeAttached();

    // ---- 2. A plain message completes on the local provider ----------------
    const plainPrompt = `Prepare the release checklist ${Date.now()}`;
    const plainSend = await sendViaComposer(page, plainPrompt);
    expect(plainSend.run_id, 'the 201 body must link the message to its run').toBeTruthy();
    expect(plainSend.run_status).toBe('completed');

    await expect(
      page.getByTestId('user-message').filter({ hasText: plainPrompt }),
    ).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId('assistant-message').last()).toBeVisible({
      timeout: 20_000,
    });

    const afterPlain = await listMessages(request, token);
    expect(afterPlain.length).toBeGreaterThan(before.length);
    const persistedUser = afterPlain.find((message) => message.content === plainPrompt);
    expect(persistedUser, 'the user message must be persisted server-side').toBeTruthy();
    expect(persistedUser!.role).toBe('user');

    // The acceptance criteria of the chat cycle: the run linked to the message
    // reached `completed` and produced an answer (docs/API.md `Run.status`).
    const plainRun = await waitForRunStatus(request, token, plainSend.run_id!, ['completed']);
    expect(plainRun.output_text ?? '', 'the run must carry the generated answer').not.toBe(
      '',
    );

    const assistantReply = afterPlain
      .filter((message) => message.role === 'assistant')
      .at(-1);
    expect(assistantReply, 'the assistant reply must be persisted server-side').toBeTruthy();

    // History is server state: a reload rebuilds the same conversation.
    await page.reload();
    await expect(page.getByTestId('message-input')).toBeVisible();
    await expect(
      page.getByTestId('user-message').filter({ hasText: plainPrompt }),
    ).toBeVisible();
    await expect(page.getByTestId('assistant-message').last()).toBeVisible();

    // ---- 3. A gated tool call pauses, is approved in the UI, completes -----
    const toolPrompt = `Record the audit trail [CALL_APPROVAL_TOOL: e2e chat approval ${Date.now()}]`;
    const toolSend = await sendViaComposer(page, toolPrompt);
    expect(toolSend.run_id).toBeTruthy();

    // The inline tool card is the chat's own approval surface.
    await expect(page.getByTestId('tool-call-card').first()).toBeVisible({
      timeout: 20_000,
    });
    await expect(
      page.getByTestId('user-message').filter({ hasText: toolPrompt }),
    ).toBeVisible();

    // The pause is recorded on the run resource (docs/API.md `Run.status`).
    const gatedRunId = toolSend.run_id!;
    const pendingApprovals = await listApprovals(request, token);
    const pausedRun = await getRun(request, token, gatedRunId);
    expect(pausedRun.status, 'the run must pause on the approval gate').toBe(
      'awaiting_approval',
    );
    expect(toolSend.run_status).toBe('awaiting_approval');
    expect(
      toolSend.pending_approval_id,
      'the 201 body must name the pending approval',
    ).toBeTruthy();

    const pending = pendingApprovals.find(
      (approval) => approval.run_id === gatedRunId && approval.status === 'pending',
    );
    expect(pending, 'a paused run must expose its pending approval').toBeTruthy();
    expect(pending!.id, 'the approval the composer reported').toBe(
      toolSend.pending_approval_id,
    );
    expect(pending!.tool_name).toBe('workspace_note');

    // Approve through the UI. Previous runs of this suite leave their own pending
    // approvals behind in the shared CI database, so target this run's card.
    await page
      .getByTestId('tool-call-card')
      .filter({ hasText: pending!.tool_name })
      .first()
      .getByTestId('approve-tool-button')
      .click();

    // The tool observation lands in the transcript once the backend executes it.
    await expect(page.getByTestId('tool-result').last()).toContainText('Saved workspace note', {
      timeout: 20_000,
    });

    const completedRun = await waitForRunStatus(request, token, gatedRunId, ['completed']);
    expect(completedRun.output_text ?? '').toContain('Saved workspace note');

    const approvalsAfter = await listApprovals(request, token);
    const decided = approvalsAfter.find((approval) => approval.run_id === gatedRunId);
    expect(decided?.status, 'the human decision must be recorded').toBe('approved');

    const afterApproval = await listMessages(request, token);
    const toolMessage = afterApproval.find(
      (message) => message.role === 'tool' && message.content.includes('Saved workspace note'),
    );
    expect(toolMessage, 'the tool result must be appended to the conversation').toBeTruthy();

    // ---- 4. Monotonic, replayable timeline for the whole cycle -------------
    const events: RunEvent[] = await getRunEvents(request, token, gatedRunId);
    for (let index = 1; index < events.length; index += 1) {
      expect(events[index]!.sequence).toBeGreaterThan(events[index - 1]!.sequence);
    }
    const types = events.map((event) => event.event_type);
    for (const required of [
      'run.started',
      'agent.stream',
      'approval.requested',
      'approval.approved',
      'tool.execution.completed',
      'run.completed',
    ]) {
      expect(types, `the timeline must contain ${required}`).toContain(required);
    }

    // `after_sequence` is exclusive: a client that resumes mid-timeline receives
    // exactly the events it has not seen yet, in order.
    const cursor = events[Math.floor(events.length / 2)]!.sequence;
    const replayed = await getRunEvents(request, token, gatedRunId, cursor);
    expect(replayed.map((event) => event.event_id)).toEqual(
      events.filter((event) => event.sequence > cursor).map((event) => event.event_id),
    );
  });

  test('the chat page renders the same durable conversation in Arabic (RTL) and English (LTR)', async ({
    page,
    request,
  }) => {
    const token = await signIn(page, request);

    for (const locale of ['ar', 'en'] as const) {
      await page.goto('/chat');
      await page.evaluate((lng) => localStorage.setItem('i18nextLng', lng), locale);
      await page.reload();

      await expect(page.getByTestId('app-shell')).toBeVisible();
      await expect(page.getByTestId('chat-heading')).toBeVisible();
      await expect(page.locator('html')).toHaveAttribute('lang', locale);
      await expect(page.locator('html')).toHaveAttribute(
        'dir',
        locale === 'ar' ? 'rtl' : 'ltr',
      );
      await expect(page.getByTestId('chat-heading')).toHaveText(
        locale === 'ar' ? 'الدردشة' : 'Chat',
      );

      const label = locale === 'ar' ? `ملاحظة ${Date.now()}` : `note ${Date.now()}`;
      const sent = await sendViaComposer(page, label);
      expect(sent.run_status, 'a plain message completes on the local provider').toBe(
        'completed',
      );
      await expect(
        page.getByTestId('user-message').filter({ hasText: label }),
      ).toBeVisible({ timeout: 15_000 });
      await expect(page.getByTestId('assistant-message').last()).toBeVisible({
        timeout: 20_000,
      });
    }

    // Both locales wrote into the one persisted conversation the page renders.
    const messages: Message[] = await listMessages(request, token);
    expect(messages.filter((message) => message.role === 'user').length).toBeGreaterThanOrEqual(2);
    expect(messages.some((message) => message.role === 'assistant')).toBe(true);
  });

  test('an unauthenticated visitor never sees the conversation transcript', async ({
    browser,
    request,
  }) => {
    // Security Q5 for the UI: without a session the chat page must not render
    // server data, and the API must refuse the request with 401.
    const unauthMessages = await apiJson<{ detail: string }>(
      request,
      'GET',
      '/api/conversations/default/messages',
    );
    expect(unauthMessages.status, 'the messages route must require a session').toBe(401);

    const context = await browser.newContext();
    const page = await context.newPage();
    try {
      await page.goto('/chat');
      await expect(page.getByTestId('app-shell')).toBeVisible();
      await expect(page.getByTestId('chat-heading')).toBeVisible();
      await expect(page.getByTestId('chat-error')).toBeVisible();
      await expect(page.getByTestId('assistant-message')).toHaveCount(0);
    } finally {
      await context.close();
    }
  });
});
