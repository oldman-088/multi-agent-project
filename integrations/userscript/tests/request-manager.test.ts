// Request manager: submission, duplicate protection, and the typed error states
// (SPEC §6 Phase 1.3, and the acceptance criteria for SELECTOR_NOT_FOUND,
// SESSION_EXPIRED, and UNCERTAIN_SUBMISSION).

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { RequestManager } from '../src/core/request-manager';
import type { RequestManagerOptions } from '../src/core/request-manager';
import type { NormalizedResponse } from '../src/core/normalizer';
import type { NexusError } from '../src/core/errors';
import { mockAdapter, renderMockPage, show } from './fixtures';

interface ReaderHandles {
  onDelta: (delta: string, fullText: string) => void;
  onComplete: (fullText: string) => void;
  onError: (error: NexusError) => void;
  start: () => void;
  stop: () => void;
  text?: string;
  started: boolean;
}

/** A hand-driven streaming reader so submission tests never depend on timers. */
function fakeReader() {
  let handles: ReaderHandles | null = null;
  const factory = (incoming: Omit<ReaderHandles, 'start' | 'stop' | 'started'>): ReaderHandles => {
    handles = {
      ...incoming,
      text: '',
      started: false,
      start() {
        handles!.started = true;
      },
      stop() {
        handles!.started = false;
      },
    };
    return handles;
  };
  return { factory, get current(): ReaderHandles | null { return handles; } };
}

function managerWith(overrides: Partial<RequestManagerOptions> = {}) {
  const responses: NormalizedResponse[] = [];
  const streams: { delta: string; full: string }[] = [];
  const adapter = mockAdapter();
  const reader = fakeReader();
  const manager = new RequestManager({
    getAdapter: () => adapter,
    onResponse: (response) => responses.push(response),
    onStream: (delta, full) => streams.push({ delta, full }),
    readerFactory: reader.factory,
    connectionId: 'conn_test',
    ...overrides,
  });
  return { manager, responses, streams, reader, adapter };
}

let promptClicks = 0;

beforeEach(() => {
  renderMockPage();
  promptClicks = 0;
  document.getElementById('send-button')?.addEventListener('click', () => {
    promptClicks += 1;
  });
});

afterEach(() => {
  vi.useRealTimers();
});

describe('prompt submission', () => {
  it('writes the prompt into the provider input and clicks send exactly once', () => {
    const { manager } = managerWith();
    const record = manager.handleSendMessage({
      requestId: 'req_1',
      idempotencyKey: 'idem_1',
      prompt: 'Write a haiku about bridges',
    });

    const input = document.getElementById('prompt-textarea') as HTMLTextAreaElement;
    expect(input.value).toBe('Write a haiku about bridges');
    expect(promptClicks).toBe(1);
    expect(record.phase).toBe('generating');
    expect(record.submitted).toBe(true);
  });

  it('starts the streaming reader only after the send click', () => {
    const { manager, reader } = managerWith();
    manager.handleSendMessage({ requestId: 'req_1', idempotencyKey: 'idem_1', prompt: 'x' });
    expect(reader.current?.started).toBe(true);
  });

  it('ignores a duplicate idempotency key without touching the page again', () => {
    const { manager, responses } = managerWith();
    manager.handleSendMessage({ requestId: 'req_1', idempotencyKey: 'idem_same', prompt: 'first' });
    const second = manager.handleSendMessage({
      requestId: 'req_2',
      idempotencyKey: 'idem_same',
      prompt: 'second',
    });

    expect(promptClicks).toBe(1);
    expect(second.requestId).toBe('req_1');
    expect(manager.isDuplicate('idem_same')).toBe(true);
    expect(responses).toHaveLength(0);
    expect((document.getElementById('prompt-textarea') as HTMLTextAreaElement).value).toBe('first');
  });

  it('forwards stream deltas and completes with a normalized response', () => {
    const { manager, responses, streams } = managerWith();
    const record = manager.handleSendMessage({
      requestId: 'req_1',
      idempotencyKey: 'idem_1',
      prompt: 'question',
    });
    // @ts-expect-error — the test reaches into the fake reader it installed
    manager['activeReader'].onDelta('Hel', 'Hel');
    // @ts-expect-error — same
    manager['activeReader'].onDelta('lo', 'Hello');
    // @ts-expect-error — same
    manager['activeReader'].onComplete('Hello world');

    expect(streams.map((entry) => entry.delta)).toEqual(['Hel', 'lo']);
    expect(responses).toHaveLength(1);
    expect(responses[0]).toMatchObject({
      request_id: 'req_1',
      idempotency_key: 'idem_1',
      connection_id: 'conn_test',
      kind: 'browser_session',
      provider_instance: 'mock',
      status: 'completed',
      content: 'Hello world',
      usage: null,
      attachments: [],
      error: null,
    });
    expect(responses[0].duration_ms).toBeGreaterThanOrEqual(0);
    expect(record.phase).toBe('completed');
  });

  it('strips reasoning blocks out of the normalised content', () => {
    const { manager, responses } = managerWith();
    manager.handleSendMessage({ requestId: 'req_1', idempotencyKey: 'k1', prompt: 'q' });
    // @ts-expect-error — reaching into the fake reader
    manager['activeReader'].onComplete('<think>hidden plan</think>The real answer.');
    expect(responses[0].content).toBe('The real answer.');
  });

  it('maps a missing input selector to SELECTOR_NOT_FOUND', () => {
    const { manager, responses } = managerWith();
    document.getElementById('prompt-textarea')?.setAttribute('id', 'prompt-input-v2');

    manager.handleSendMessage({ requestId: 'req_1', idempotencyKey: 'k1', prompt: 'q' });

    expect(promptClicks).toBe(0);
    expect(responses).toHaveLength(1);
    expect(responses[0].status).toBe('failed');
    expect(responses[0].error?.code).toBe('SELECTOR_NOT_FOUND');
  });

  it('maps a missing send selector to SELECTOR_NOT_FOUND', () => {
    const { manager, responses } = managerWith();
    document.getElementById('send-button')?.setAttribute('id', 'send-v2');

    manager.handleSendMessage({ requestId: 'req_1', idempotencyKey: 'k1', prompt: 'q' });
    expect(responses[0].error?.code).toBe('SELECTOR_NOT_FOUND');
    expect(promptClicks).toBe(0);
  });

  it('maps a session-expired banner to SESSION_EXPIRED and submits nothing', () => {
    const { manager, responses } = managerWith();
    show('session-expired-banner');

    manager.handleSendMessage({ requestId: 'req_1', idempotencyKey: 'k1', prompt: 'q' });

    expect(responses).toHaveLength(1);
    expect(responses[0].status).toBe('failed');
    expect(responses[0].error?.code).toBe('SESSION_EXPIRED');
    expect(promptClicks).toBe(0);
    expect((document.getElementById('prompt-textarea') as HTMLTextAreaElement).value).toBe('');
  });

  it('maps a login wall to SESSION_EXPIRED', () => {
    const { manager, responses } = managerWith();
    show('login-wall');
    manager.handleSendMessage({ requestId: 'req_1', idempotencyKey: 'k1', prompt: 'q' });
    expect(responses[0].error?.code).toBe('SESSION_EXPIRED');
  });

  it('maps a verification wall to USER_ACTION_REQUIRED and never interacts with it', () => {
    const { manager, responses } = managerWith();
    show('manual-verification-wall');

    manager.handleSendMessage({ requestId: 'req_1', idempotencyKey: 'k1', prompt: 'q' });

    expect(responses[0].error?.code).toBe('USER_ACTION_REQUIRED');
    expect(promptClicks).toBe(0);
    // The wall is untouched: it may only be resolved by the human.
    expect(document.getElementById('manual-verification-wall')?.hidden).toBe(false);
  });

  it.each([
    ['rate-limit-banner', 'RATE_LIMITED'],
    ['tool-limit-banner', 'TOOL_CALL_LIMIT'],
    ['error-banner', 'SEND_FAILED'],
  ])('maps %s to %s', (bannerId, code) => {
    const { manager, responses } = managerWith();
    show(bannerId);
    manager.handleSendMessage({ requestId: 'req_1', idempotencyKey: 'k1', prompt: 'q' });
    expect(responses[0].error?.code).toBe(code);
  });
});

describe('cancellation and UNCERTAIN_SUBMISSION', () => {
  it('cancels an in-flight request with a cancelled status', () => {
    const { manager, responses } = managerWith();
    manager.handleSendMessage({ requestId: 'req_1', idempotencyKey: 'k1', prompt: 'q' });
    const response = manager.cancel('req_1', 'cancelled');

    expect(response?.status).toBe('cancelled');
    expect(responses).toHaveLength(1);
    expect(manager.find('req_1')?.phase).toBe('cancelled');
  });

  it('reports UNCERTAIN_SUBMISSION when the page is restored mid-request and never resubmits', () => {
    const { manager, responses } = managerWith();
    manager.handleSendMessage({ requestId: 'req_1', idempotencyKey: 'k1', prompt: 'q' });
    expect(promptClicks).toBe(1);

    const response = manager.onPageRestored();

    expect(response?.status).toBe('uncertain');
    expect(response?.error?.code).toBe('UNCERTAIN_SUBMISSION');
    expect(response?.content).toBe('');
    // No second submission, ever.
    expect(promptClicks).toBe(1);
    expect(responses).toHaveLength(1);
    expect(manager.find('req_1')?.phase).toBe('uncertain');
  });

  it('reports UNCERTAIN_SUBMISSION when the socket dies mid-request', () => {
    const { manager, responses } = managerWith();
    manager.handleSendMessage({ requestId: 'req_1', idempotencyKey: 'k1', prompt: 'q' });
    const response = manager.cancel('req_1', 'uncertain');
    expect(response?.status).toBe('uncertain');
    expect(response?.error?.code).toBe('UNCERTAIN_SUBMISSION');
    expect(promptClicks).toBe(1);
    expect(responses).toHaveLength(1);
  });

  it('does nothing when the page is restored with no request in flight', () => {
    const { manager, responses } = managerWith();
    expect(manager.onPageRestored()).toBeNull();
    expect(responses).toHaveLength(0);
  });

  it('ignores a cancel for an unknown or already-finished request', () => {
    const { manager, responses } = managerWith();
    expect(manager.cancel('req_missing')).toBeNull();
    manager.handleSendMessage({ requestId: 'req_1', idempotencyKey: 'k1', prompt: 'q' });
    // @ts-expect-error — reaching into the fake reader
    manager['activeReader'].onComplete('done');
    expect(manager.cancel('req_1')).toBeNull();
    expect(responses).toHaveLength(1);
  });
});
