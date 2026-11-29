// Bridge client, heartbeat, and reconnection tests (SPEC §6 Phase 1.3).
//
// The behaviour that matters here is what happens when the bridge goes away: the
// userscript must back off exponentially, stop on a fatal close code instead of
// spinning, and report an in-flight request as UNCERTAIN_SUBMISSION rather than
// resubmitting it.

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ExponentialBackoff } from '../src/core/backoff';
import { BridgeClient, FATAL_CLOSE_REASONS, closeReasonFor, CLOSE_CODES } from '../src/core/bridge-client';
import { ConnectionSupervisor } from '../src/core/connection';
import { Heartbeat } from '../src/core/heartbeat';
import type { MessageHandler } from '../src/core/message-handler';
import type { RequestManager } from '../src/core/request-manager';
import { FakeSocket, flush, memoryStorage } from './fixtures';

beforeEach(() => {
  FakeSocket.reset();
});

describe('exponential backoff', () => {
  it('doubles the ceiling per attempt and caps at maxMs', () => {
    const backoff = new ExponentialBackoff({ baseMs: 100, maxMs: 1_000, random: () => 1 });
    expect(backoff.ceiling()).toBe(100);
    expect(backoff.next()).toBe(100);
    expect(backoff.next()).toBe(200);
    expect(backoff.next()).toBe(400);
    expect(backoff.next()).toBe(800);
    expect(backoff.next()).toBe(1_000);
    expect(backoff.next()).toBe(1_000);
    expect(backoff.attempts).toBe(6);
  });

  it('applies full jitter within the ceiling', () => {
    const backoff = new ExponentialBackoff({ baseMs: 1_000, random: () => 0.25 });
    expect(backoff.next()).toBe(250);
    backoff.reset();
    expect(backoff.attempts).toBe(0);
  });

  it('describes the wait for the UI', () => {
    const backoff = new ExponentialBackoff({ baseMs: 500, maxMs: 30_000 });
    expect(backoff.describe(0)).toBe('Reconnecting in up to 0.5s (attempt 1)');
    expect(backoff.describe(2)).toBe('Reconnecting in up to 2.0s (attempt 3)');
  });
});

describe('close-code mapping', () => {
  it('maps every documented bridge close code', () => {
    expect(closeReasonFor(CLOSE_CODES.BAD_CREDENTIAL)).toBe('bad_credential');
    expect(closeReasonFor(CLOSE_CODES.ORIGIN_REFUSED)).toBe('origin_refused');
    expect(closeReasonFor(CLOSE_CODES.NOT_REGISTERED)).toBe('not_registered');
    expect(closeReasonFor(CLOSE_CODES.REVOKED)).toBe('revoked');
    expect(closeReasonFor(CLOSE_CODES.PROTOCOL_UNSUPPORTED)).toBe('protocol_unsupported');
    expect(closeReasonFor(CLOSE_CODES.SCRIPT_TOO_OLD)).toBe('script_too_old');
    expect(closeReasonFor(CLOSE_CODES.INVALID_FRAME)).toBe('invalid_frame');
    expect(closeReasonFor(1006)).toBe('network');
    expect(closeReasonFor(1000)).toBe('client_closed');
  });

  it('treats the security/version codes as fatal and the rest as retryable', () => {
    expect(FATAL_CLOSE_REASONS).toEqual(
      expect.arrayContaining([
        'bad_credential',
        'origin_refused',
        'not_registered',
        'revoked',
        'protocol_unsupported',
        'script_too_old',
      ]),
    );
    expect(FATAL_CLOSE_REASONS).not.toContain('network');
    expect(FATAL_CLOSE_REASONS).not.toContain('invalid_frame');
  });
});

describe('bridge client handshake', () => {
  it('refuses to open a socket for a non-loopback URL', () => {
    const factory = vi.fn();
    expect(
      () =>
        new BridgeClient({
          bridgeUrl: 'ws://example.com/ws/bridge',
          identity: {
            deviceId: 'dev_1',
            deviceToken: 'devcred_x',
            userscriptVersion: '1.0.0',
            origin: 'http://mock.local',
          },
          socketFactory: factory,
        }),
    ).toThrow(/127\.0\.0\.1/);
    expect(factory).not.toHaveBeenCalled();
  });

  it('presents protocol version, device identity, origin, and page state on open', () => {
    const client = new BridgeClient({
      bridgeUrl: 'ws://127.0.0.1:8765/ws/bridge',
      identity: {
        deviceId: 'dev_abc',
        deviceToken: 'devcred_secret',
        userscriptVersion: '1.0.0',
        origin: 'http://mock.local',
        state: 'WAITING_FOR_USER',
      },
      socketFactory: (url) => new FakeSocket(url),
    });
    client.connect();
    const socket = FakeSocket.latest();
    expect(socket.url).toBe('ws://127.0.0.1:8765/ws/bridge');
    socket.open();

    const [handshake] = socket.frames();
    expect(handshake).toEqual({
      protocol_version: '1.0',
      type: 'HEARTBEAT',
      device_id: 'dev_abc',
      device_token: 'devcred_secret',
      userscript_version: '1.0.0',
      origin: 'http://mock.local',
      state: 'WAITING_FOR_USER',
    });
  });

  it('queues frames until the socket opens, then sends them in order', () => {
    const client = new BridgeClient({
      bridgeUrl: 'ws://127.0.0.1:8765/ws/bridge',
      identity: {
        deviceId: 'd',
        deviceToken: 't',
        userscriptVersion: '1.0.0',
        origin: 'http://mock.local',
      },
      socketFactory: (url) => new FakeSocket(url),
    });
    client.connect();
    client.send({ protocol_version: '1.0', type: 'PAGE_STATE', state: 'ready' });
    expect(client.queuedFrameCount).toBe(1);
    const socket = FakeSocket.latest();
    socket.open();
    client.flush();
    expect(socket.framesOfType('PAGE_STATE')).toHaveLength(1);
  });

  it('drops a malformed frame instead of dispatching it', () => {
    const onFrame = vi.fn();
    const client = new BridgeClient({
      bridgeUrl: 'ws://127.0.0.1:8765/ws/bridge',
      identity: { deviceId: 'd', deviceToken: 't', userscriptVersion: '1.0.0', origin: 'http://mock.local' },
      socketFactory: (url) => new FakeSocket(url),
      onFrame,
    });
    client.connect();
    const socket = FakeSocket.latest();
    socket.open();
    socket.deliver('{ not json');
    socket.deliver({ protocol_version: '9.9', type: 'HEARTBEAT_ACK' });
    expect(onFrame).not.toHaveBeenCalled();

    socket.deliver({ protocol_version: '1.0', type: 'HEARTBEAT_ACK' });
    expect(onFrame).toHaveBeenCalledWith({ type: 'HEARTBEAT_ACK', protocol_version: '1.0' });
  });

  it('reports the close reason to the supervisor', () => {
    const onClose = vi.fn();
    const client = new BridgeClient({
      bridgeUrl: 'ws://127.0.0.1:8765/ws/bridge',
      identity: { deviceId: 'd', deviceToken: 't', userscriptVersion: '1.0.0', origin: 'http://mock.local' },
      socketFactory: (url) => new FakeSocket(url),
      onClose,
    });
    client.connect();
    FakeSocket.latest().open();
    FakeSocket.latest().serverClose(4408);
    expect(onClose).toHaveBeenCalledWith('revoked', 4408);
  });
});

describe('heartbeat', () => {
  it('declares the socket stale when no ACK arrives within the timeout', () => {
    let now = 0;
    const onBeat = vi.fn();
    const onTimeout = vi.fn();
    const heartbeat = new Heartbeat({ intervalMs: 10, timeoutMs: 30, onBeat, onTimeout, now: () => now });
    heartbeat.start();
    now = 10;
    heartbeat.tick();
    expect(onBeat).toHaveBeenCalledTimes(1);
    now = 100;
    heartbeat.tick();
    expect(onTimeout).toHaveBeenCalledTimes(1);
    expect(heartbeat.isRunning).toBe(false);
  });

  it('stays healthy while ACKs keep arriving', () => {
    let now = 0;
    const onTimeout = vi.fn();
    const heartbeat = new Heartbeat({ intervalMs: 10, timeoutMs: 30, onBeat: () => undefined, onTimeout, now: () => now });
    heartbeat.start();
    for (let tick = 0; tick < 3; tick += 1) {
      now += 10;
      heartbeat.acknowledge('bst_token');
      heartbeat.tick();
    }
    expect(onTimeout).not.toHaveBeenCalled();
    expect(heartbeat.sent).toBe(3);
  });
});

describe('connection supervisor', () => {
  function buildSupervisor(options: { handler?: Partial<MessageHandler>; requests?: Partial<RequestManager> } = {}) {
    const statuses: { status: string; detail?: string }[] = [];
    const client = new BridgeClient({
      bridgeUrl: 'ws://127.0.0.1:8765/ws/bridge',
      identity: { deviceId: 'd', deviceToken: 't', userscriptVersion: '1.0.0', origin: 'http://mock.local' },
      socketFactory: (url) => new FakeSocket(url),
    });
    const handler = {
      handle: vi.fn(),
      sendResponse: vi.fn(),
      publishPageState: vi.fn(() => ({ state: 'ready' })),
      sendHeartbeat: vi.fn(),
      ...options.handler,
    } as unknown as MessageHandler;
    const requests = {
      active: null,
      incomplete: () => {
        const active = (options.requests?.active ?? null) as { phase?: string } | null;
        if (!active) return null;
        if (['completed', 'failed', 'cancelled', 'uncertain'].includes(active.phase ?? '')) return null;
        return active;
      },
      cancel: vi.fn(() => null),
      ...options.requests,
    } as unknown as RequestManager;
    const delays: number[] = [];
    const supervisor = new ConnectionSupervisor({
      client,
      handler,
      requests,
      onStatus: (status, detail) => statuses.push({ status, detail }),
      backoff: { baseMs: 100, maxMs: 1_000, random: () => 1 },
      delay: async (ms) => {
        delays.push(ms);
      },
      heartbeat: { intervalMs: 1_000, timeoutMs: 5_000 },
    });
    return { supervisor, client, handler, requests, statuses, delays };
  }

  it('opens, resets the backoff, and routes frames to the handler', () => {
    const { supervisor, statuses, handler } = buildSupervisor();
    supervisor.start();
    FakeSocket.latest().open();
    expect(statuses.map((entry) => entry.status)).toEqual(['connecting', 'open']);
    FakeSocket.latest().deliver({ protocol_version: '1.0', type: 'CANCEL', request_id: 'req_1' });
    expect(handler.handle).toHaveBeenCalledWith({ type: 'CANCEL', request_id: 'req_1' });
    supervisor.stop();
  });

  it('reconnects with exponential backoff after a network close', async () => {
    const { supervisor, delays, statuses } = buildSupervisor();
    supervisor.start();
    FakeSocket.latest().open();
    const firstSocket = FakeSocket.latest();
    firstSocket.serverClose(1006);

    await flush(4);

    expect(delays).toEqual([100]);
    expect(statuses.map((entry) => entry.status)).toContain('reconnecting');
    expect(FakeSocket.instances).toHaveLength(2);
    supervisor.stop();
  });

  it('backs off further on each failed reconnect', async () => {
    const { supervisor, delays } = buildSupervisor();
    supervisor.start();
    FakeSocket.latest().open();
    FakeSocket.latest().serverClose(1006);
    await flush(4);
    FakeSocket.latest().serverClose(1006);
    await flush(4);
    expect(delays).toEqual([100, 200]);
    supervisor.stop();
  });

  it('stops instead of retrying on a fatal close code', async () => {
    const { supervisor, statuses, delays } = buildSupervisor();
    supervisor.start();
    FakeSocket.latest().open();
    FakeSocket.latest().serverClose(4426); // script too old

    await flush(4);

    expect(supervisor.currentStatus).toBe('fatal');
    expect(supervisor.closeReason).toBe('script_too_old');
    expect(statuses.at(-1)).toEqual({ status: 'fatal', detail: 'script_too_old' });
    expect(delays).toEqual([]);
    expect(FakeSocket.instances).toHaveLength(1);
  });

  it.each([
    [4401, 'bad_credential'],
    [4403, 'origin_refused'],
    [4404, 'not_registered'],
    [4408, 'revoked'],
    [4425, 'protocol_unsupported'],
  ])('treats close code %i (%s) as fatal', async (code, reason) => {
    const { supervisor } = buildSupervisor();
    supervisor.start();
    FakeSocket.latest().open();
    FakeSocket.latest().serverClose(code);
    await flush(2);
    expect(supervisor.closeReason).toBe(reason);
    expect(supervisor.currentStatus).toBe('fatal');
  });

  it('marks an in-flight request uncertain when the socket dies, exactly once', async () => {
    const sendResponse = vi.fn();
    const cancel = vi.fn(() => null);
    const { supervisor } = buildSupervisor({
      handler: { sendResponse },
      requests: { active: { requestId: 'req_9', phase: 'generating' } as never, cancel },
    });
    supervisor.start();
    FakeSocket.latest().open();
    FakeSocket.latest().serverClose(1006);

    expect(cancel).toHaveBeenCalledTimes(1);
    expect(cancel).toHaveBeenCalledWith('req_9', 'uncertain');
    // The request manager's response sink is the single path to the wire: the
    // supervisor must not send a second UNCERTAIN_SUBMISSION frame of its own.
    expect(sendResponse).not.toHaveBeenCalled();
    supervisor.stop();
  });

  it('does not resubmit after an uncertain close', async () => {
    const cancel = vi.fn(() => null);
    const { supervisor } = buildSupervisor({
      requests: { active: { requestId: 'req_9', phase: 'uncertain' } as never, cancel },
    });
    supervisor.start();
    FakeSocket.latest().open();
    FakeSocket.latest().serverClose(1006);
    // An already-terminal record is not cancelled again.
    expect(cancel).not.toHaveBeenCalled();
    supervisor.stop();
  });

  it('can restart after a fatal close once the human acts', () => {
    const { supervisor } = buildSupervisor();
    supervisor.start();
    FakeSocket.latest().open();
    FakeSocket.latest().serverClose(4408);
    expect(supervisor.currentStatus).toBe('fatal');
    supervisor.restart();
    expect(supervisor.currentStatus).toBe('connecting');
    expect(FakeSocket.instances).toHaveLength(2);
    supervisor.stop();
  });
});

describe('runtime storage', () => {
  it('falls back to a default when storage is empty', () => {
    const storage = memoryStorage();
    expect(storage.get('nexus_device_id', '')).toBe('');
  });
});
