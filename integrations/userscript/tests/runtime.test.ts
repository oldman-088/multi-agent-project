// End-to-end runtime test: bridge frames in, mock-provider DOM driven, frames out.
//
// This is the closest thing to the SPEC §6 Phase 1 DoD that can run in jsdom: a
// SEND_MESSAGE frame goes in through a fake socket, the real mock provider markup is
// submitted through the real adapter selectors, the reply streams out as deltas, and
// the final normalized response comes back on the wire — with no browser and no
// third-party account.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRuntime, USERSCRIPT_VERSION, STORAGE_KEYS } from '../src/main';
import { Logger } from '../src/core/logger';
import { FakeSocket, flush, loadMockProvider, memoryStorage, renderMockPage } from './fixtures';
import { readAdapterYaml } from './fixtures';

const DEVICE = {
  [STORAGE_KEYS.deviceId]: 'dev_test',
  [STORAGE_KEYS.deviceToken]: 'devcred_test_token',
  [STORAGE_KEYS.provider]: 'mock',
  [STORAGE_KEYS.bridgeUrl]: 'ws://127.0.0.1:8765/ws/bridge',
  [STORAGE_KEYS.adapterYaml]: readAdapterYaml('mock'),
};

function quietLogger() {
  return new Logger({ level: 'error', sink: () => undefined });
}

function startRuntime(overrides: Record<string, string> = {}, extra: Parameters<typeof createRuntime>[0] = {}) {
  const storage = memoryStorage({ ...DEVICE, ...overrides });
  const runtime = createRuntime({
    storage,
    socketFactory: (url) => new FakeSocket(url),
    logger: quietLogger(),
    delay: async () => undefined,
    location: { href: 'http://mock.local/chat', origin: 'http://mock.local' },
    ...extra,
  });
  return { runtime, storage };
}

async function openSocket() {
  const socket = FakeSocket.latest();
  socket.open();
  return socket;
}

/** Replace the mock provider's textarea-driven submit with a synchronous reply. */
function stubProviderReply(text: string) {
  const reply = document.getElementById('assistant-reply')!;
  document.getElementById('send-button')?.addEventListener('click', () => {
    reply.textContent = '';
    for (const word of text.split(' ')) {
      reply.textContent = reply.textContent ? `${reply.textContent} ${word}` : word;
    }
    document.getElementById('generating-spinner')?.setAttribute('hidden', '');
    // The reader polls; give it a stable text with no indicator.
    document.getElementById('generating-spinner')?.remove();
  });
}

beforeEach(() => {
  renderMockPage();
  FakeSocket.reset();
  window.localStorage?.clear?.();
  // The fixture markup ships the banners/spinner as `hidden` to mirror the real page;
  // the mock normally reveals them via the `hidden` attribute, so start from a page
  // where the banner elements *exist* but nothing is flagged as active.
  for (const element of Array.from(document.querySelectorAll('[hidden]'))) {
    (element as HTMLElement).hidden = true;
  }
});

afterEach(() => {
  vi.useRealTimers();
});

describe('runtime boot', () => {
  it('does nothing when the browser is not paired, and says why', () => {
    const { runtime } = startRuntime({ [STORAGE_KEYS.deviceId]: '', [STORAGE_KEYS.deviceToken]: '' });
    expect(runtime.supervisor).toBeNull();
    expect(runtime.status()).toBe('unconfigured');
    expect(FakeSocket.instances).toHaveLength(0);
  });

  it('refuses a non-loopback bridge URL before constructing a socket', () => {
    const { runtime } = startRuntime({ [STORAGE_KEYS.bridgeUrl]: 'ws://evil.example/ws/bridge' });
    expect(runtime.supervisor).toBeNull();
    expect(runtime.status()).toBe('unconfigured');
    expect(FakeSocket.instances).toHaveLength(0);
  });

  it('connects to the loopback bridge and asks for the live adapter', async () => {
    const { runtime } = startRuntime();
    expect(runtime.supervisor).not.toBeNull();
    await openSocket();
    const socket = FakeSocket.latest();
    const types = socket.frames().map((frame) => frame.type);
    expect(types).toContain('HEARTBEAT');
    expect(types).toContain('GET_ADAPTER');
    const heartbeat = socket.framesOfType('HEARTBEAT')[0];
    expect(heartbeat.userscript_version).toBe(USERSCRIPT_VERSION);
    expect(heartbeat.origin).toBe('http://mock.local');
  });
});

describe('a prompt round trip', () => {
  it('submits through the visible UI, streams deltas, and returns a normalized response', async () => {
    const { runtime } = startRuntime();
    const socket = await openSocket();
    stubProviderReply('Hello from the mock provider');

    socket.deliver({
      protocol_version: '1.0',
      type: 'SEND_MESSAGE',
      request_id: 'req_e2e',
      idempotency_key: 'idem_e2e',
      prompt: 'Please summarise the bridge',
    });

    expect((document.getElementById('prompt-textarea') as HTMLTextAreaElement).value).toBe(
      'Please summarise the bridge',
    );
    expect(runtime.requests?.find('req_e2e')?.phase).toBe('generating');

    // The real StreamingReader polls; the completion rules need the indicator gone
    // and the text stable, which `stubProviderReply` arranges on the send click.
    await flush(2);
    await new Promise((resolve) => setTimeout(resolve, 600));
    await flush(2);

    const responses = socket.framesOfType('RESPONSE');
    expect(responses).toHaveLength(1);
    const response = responses[0].response as Record<string, unknown>;
    expect(response).toMatchObject({
      request_id: 'req_e2e',
      idempotency_key: 'idem_e2e',
      kind: 'browser_session',
      provider_instance: 'mock',
      status: 'completed',
      content: 'Hello from the mock provider',
      usage: null,
    });
  });

  it('streams text deltas to the bridge while the provider is still generating', async () => {
    startRuntime();
    const socket = await openSocket();
    // The real mock provider streams the reply token by token, so the deltas are
    // produced by the MutationObserver and not by a stub.
    loadMockProvider();

    socket.deliver({
      protocol_version: '1.0',
      type: 'SEND_MESSAGE',
      request_id: 'req_delta',
      idempotency_key: 'idem_delta',
      prompt: 'stream this back',
    });

    await new Promise((resolve) => setTimeout(resolve, 150));

    const deltas = socket.framesOfType('RESPONSE_DELTA');
    expect(deltas.length).toBeGreaterThan(0);
    expect(deltas[0].request_id).toBe('req_delta');
    expect(String(deltas[0].delta).length).toBeGreaterThan(0);
    // The character counter only grows, so the bridge can render the answer live.
    const characters = deltas.map((frame) => frame.characters as number);
    expect(characters.at(-1)!).toBeGreaterThan(characters[0]!);
    // The answer is still streaming: no final response has been sent yet.
    expect(socket.framesOfType('RESPONSE')).toHaveLength(0);

    (window as unknown as { MockProvider?: { stopGeneration(): void } }).MockProvider?.stopGeneration();
  });

  it('ignores a redelivered frame with the same idempotency key', async () => {
    const { runtime } = startRuntime();
    const socket = await openSocket();
    stubProviderReply('once');

    const frame = {
      protocol_version: '1.0',
      type: 'SEND_MESSAGE',
      request_id: 'req_dup',
      idempotency_key: 'idem_dup',
      prompt: 'do not run twice',
    };
    socket.deliver(frame);
    socket.deliver({ ...frame, request_id: 'req_dup_2' });

    expect(runtime.requests?.recordCount).toBe(1);
    expect(socket.framesOfType('RESPONSE')).toHaveLength(0);
  });

  it('adopts an adapter pushed by the bridge without a rebuild', async () => {
    const { runtime } = startRuntime();
    const socket = await openSocket();

    const repaired = readAdapterYaml('mock').replace('#prompt-textarea', '#prompt-input-v2');
    socket.deliver({ protocol_version: '1.0', type: 'ADAPTER', provider: 'mock', version: 2, yaml: repaired });

    expect(runtime.handler?.currentAdapter().selectors.input).toBe('#prompt-input-v2');
    expect(runtime.handler?.currentAdapter().version).toBe(2);
  });

  it('reports ADAPTER_BROKEN when the bridge pushes an invalid adapter', async () => {
    startRuntime();
    const socket = await openSocket();
    socket.deliver({ protocol_version: '1.0', type: 'ADAPTER', provider: 'mock', yaml: 'provider: [' });
    const broken = socket.framesOfType('ADAPTER_BROKEN');
    expect(broken).toHaveLength(1);
    expect(broken[0].request_id).toBeNull();
  });

  it('sends SESSION_EXPIRED and never interacts with the wall', async () => {
    const { runtime } = startRuntime();
    const socket = await openSocket();
    document.getElementById('session-expired-banner')?.removeAttribute('hidden');

    socket.deliver({
      protocol_version: '1.0',
      type: 'SEND_MESSAGE',
      request_id: 'req_expired',
      idempotency_key: 'idem_expired',
      prompt: 'anything',
    });

    const responses = socket.framesOfType('RESPONSE');
    expect(responses).toHaveLength(1);
    expect((responses[0].response as Record<string, unknown>).status).toBe('failed');
    expect((responses[0].response as Record<string, unknown>).error).toMatchObject({
      code: 'SESSION_EXPIRED',
    });
    expect(runtime.requests?.find('req_expired')?.phase).toBe('failed');
  });

  it('sends ADAPTER_BROKEN (SELECTOR_NOT_FOUND) when the provider redesigns its input', async () => {
    startRuntime();
    await openSocket();
    const socket = FakeSocket.latest();
    document.getElementById('prompt-textarea')?.setAttribute('id', 'prompt-input-v2');

    socket.deliver({
      protocol_version: '1.0',
      type: 'SEND_MESSAGE',
      request_id: 'req_sel',
      idempotency_key: 'idem_sel',
      prompt: 'anything',
    });

    const responses = socket.framesOfType('RESPONSE');
    expect((responses[0].response as Record<string, unknown>).error).toMatchObject({
      code: 'SELECTOR_NOT_FOUND',
    });
    const broken = socket.framesOfType('ADAPTER_BROKEN');
    expect(broken[0].request_id).toBe('req_sel');
    // Never leak the selector or page text into the wire reason.
    expect(String(broken[0].reason)).not.toContain('prompt-input-v2');
  });

  it('reports UNCERTAIN_SUBMISSION on a page restore and does not resubmit', async () => {
    const { runtime } = startRuntime();
    await openSocket();
    const socket = FakeSocket.latest();
    document.getElementById('send-button')?.addEventListener('click', () => {
      /* the provider never answers: the page is reloaded mid-stream */
    });

    socket.deliver({
      protocol_version: '1.0',
      type: 'SEND_MESSAGE',
      request_id: 'req_restore',
      idempotency_key: 'idem_restore',
      prompt: 'long generation',
    });

    const event = new Event('pageshow') as PageTransitionEvent;
    Object.defineProperty(event, 'persisted', { value: true });
    window.dispatchEvent(event);
    await flush(2);

    // A restore may replace the socket, so look at every frame sent on every socket.
    const responses = FakeSocket.instances.flatMap((instance) => instance.framesOfType('RESPONSE'));
    const statuses = responses.map((frame) => (frame.response as Record<string, unknown>).status);
    expect(statuses).toContain('uncertain');
    const uncertain = responses.find(
      (frame) => (frame.response as Record<string, unknown>).status === 'uncertain',
    )!;
    expect((uncertain.response as Record<string, unknown>).error).toMatchObject({
      code: 'UNCERTAIN_SUBMISSION',
    });
    expect(runtime.requests?.find('req_restore')?.submitted).toBe(true);
    // Whatever happens next, the request is reported at most once as uncertain and is
    // never resubmitted: exactly one `submitted` record, no second SEND.
    expect(
      responses.filter(
        (frame) => (frame.response as Record<string, unknown>).status === 'uncertain',
      ),
    ).toHaveLength(1);
  });

  it('honours a CANCEL frame', async () => {
    const { runtime } = startRuntime();
    const socket = await openSocket();
    socket.deliver({
      protocol_version: '1.0',
      type: 'SEND_MESSAGE',
      request_id: 'req_cancel',
      idempotency_key: 'idem_cancel',
      prompt: 'stop me',
    });
    socket.deliver({ protocol_version: '1.0', type: 'CANCEL', request_id: 'req_cancel' });

    const responses = socket.framesOfType('RESPONSE');
    expect((responses.at(-1)?.response as Record<string, unknown>).status).toBe('cancelled');
    expect(runtime.requests?.find('req_cancel')?.phase).toBe('cancelled');
  });
});

describe('reconnection', () => {
  it('reconnects when the bridge restarts', async () => {
    startRuntime();
    const first = await openSocket();
    first.serverClose(1006);
    await flush(4);
    expect(FakeSocket.instances).toHaveLength(2);
    const second = await openSocket();
    expect(second.framesOfType('HEARTBEAT')).toHaveLength(1);
  });

  it('stops permanently when the script is too old', async () => {
    const { runtime } = startRuntime();
    const socket = await openSocket();
    socket.serverClose(4426);
    await flush(4);
    expect(runtime.supervisor?.currentStatus).toBe('fatal');
    expect(FakeSocket.instances).toHaveLength(1);
  });
});
