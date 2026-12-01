import { expect, test, type Page } from '@playwright/test';
import { request as nodeHttpRequest } from 'node:http';
import { randomBytes } from 'node:crypto';
import { spawn, type ChildProcessByStdio } from 'node:child_process';
import type { Readable } from 'node:stream';
import { delimiter } from 'node:path';
import { createServer, type AddressInfo } from 'node:net';
import { FRONTEND_BASE } from './support/journeys';

/**
 * Journey 13 — the standalone bridge WebSocket runner.
 *
 * `spec_browser_bridge.spec.ts` drives the userscript against a fake socket and
 * Journey 11 drives the REST pairing surface against the backend's in-process
 * bridge. Neither touches the real socket protocol. This journey starts the
 * documented standalone process (`python -m integrations.browser_bridge.src.app`,
 * loopback-only on its own port) and speaks the wire protocol to it from a page in
 * the browser, so the three boundaries the task names are exercised for real:
 *
 *  1. **Origin verification** — an unlisted `Origin` is refused before the WebSocket
 *     upgrade is even accepted, and a frame that lies about its origin closes the
 *     socket with `4403`;
 *  2. **credential auth** — pairing over the socket, the `bst_` session credential
 *     heartbeat renewal, `4401` for a bad credential and `4404` for an unknown
 *     device, plus the per-tab wait queue and its replay after a reconnect;
 *  3. **secret stripping** — nothing a page says (selector errors, typed errors,
 *     titles, its own log lines) and no prompt text ever reaches the frames the
 *     bridge answers or the operational log tail it serves.
 *
 * The bridge is started by the suite itself because the CI `e2e` job runs only the
 * backend and the frontend; the standalone runner is a host process by design
 * (docs/DEPLOYMENT.md §5.2), so the journey owns its lifecycle.
 */

const BRIDGE_MODULE = 'integrations.browser_bridge.src.app:app';
/** `python3` unless the environment names the interpreter explicitly. */
const BRIDGE_PYTHON = process.env.NEXUS_BRIDGE_PYTHON ?? 'python3';
/** Per-frame wait, generous enough for CI and short enough to fail loudly. */
const FRAME_TIMEOUT_MS = 12_000;

interface WireFrame {
  type: string;
  code?: string;
  request_id?: string;
  [key: string]: unknown;
}

interface BridgeHandle {
  port: number;
  origin: string;
  process: ChildProcessByStdio<null, Readable, Readable>;
}

const state: { bridge?: BridgeHandle } = {};

async function reservePort(): Promise<number> {
  return await new Promise((resolve, reject) => {
    const probe = createServer();
    probe.once('error', reject);
    probe.listen(0, '127.0.0.1', () => {
      const port = (probe.address() as AddressInfo).port;
      probe.close(() => resolve(port));
    });
  });
}

async function fetchJson(
  url: string,
  timeoutMs = 0,
): Promise<{ status: number; body: string }> {
  return await new Promise((resolve, reject) => {
    const req = nodeHttpRequest(url, (response) => {
      let body = '';
      response.setEncoding('utf8');
      response.on('data', (chunk: string) => {
        body += chunk;
      });
      response.on('end', () =>
        resolve({ status: response.statusCode ?? 0, body }),
      );
    });
    if (timeoutMs > 0) {
      // A probe must never outlive its poll: a port briefly held by a half-closed
      // listener answers nothing, and a hung probe hides a child that already died.
      req.setTimeout(timeoutMs, () => {
        req.destroy(new Error(`probe timed out after ${String(timeoutMs)}ms`));
      });
    }
    req.on('error', reject);
    req.end();
  });
}

/** The raw upgrade handshake, so a refused `Origin` can be told from a closed socket. */
async function handshakeStatus(port: number, origin?: string): Promise<number> {
  return await new Promise((resolve, reject) => {
    const headers: Record<string, string> = {
      Connection: 'Upgrade',
      Upgrade: 'websocket',
      'Sec-WebSocket-Key': randomBytes(16).toString('base64'),
      'Sec-WebSocket-Version': '13',
      Host: `127.0.0.1:${port}`,
    };
    if (origin !== undefined) {
      headers.Origin = origin;
    }
    const req = nodeHttpRequest(
      { host: '127.0.0.1', port, path: '/ws/bridge', headers },
      (response) => {
        response.resume();
        resolve(response.statusCode ?? 0);
      },
    );
    req.on('error', reject);
    req.end();
  });
}

/**
 * Start the standalone runner and wait for `GET /health`.
 *
 * The port is reserved by binding it first, so a busy runner can occasionally win the
 * race between closing the probe and binding uvicorn — which makes uvicorn exit with
 * code 3 on `address already in use`. That is retried with a fresh reservation, and the
 * child's own output is kept so any other start-up failure is readable in the CI log
 * instead of being reduced to an exit code.
 */
async function startBridge(origin: string): Promise<BridgeHandle> {
  let lastError = 'no attempt ran';

  for (let attempt = 0; attempt < 3; attempt += 1) {
    const port = await reservePort();
    const child = spawn(
      BRIDGE_PYTHON,
      [
        '-m',
        'uvicorn',
        BRIDGE_MODULE,
        '--host',
        '127.0.0.1',
        '--port',
        String(port),
        '--log-level',
        'warning',
      ],
      {
        cwd: process.cwd(),
        env: {
          ...process.env,
          // The runner is the repo-root package `integrations.browser_bridge.src.app`.
          PYTHONPATH: [process.cwd(), process.env.PYTHONPATH].filter(Boolean).join(delimiter),
          NEXUS_BRIDGE_PORT: String(port),
          NEXUS_BRIDGE_ALLOWED_ORIGINS: origin,
          NEXUS_MIN_USERSCRIPT_VERSION: '1.0.0',
        },
        stdio: ['ignore', 'pipe', 'pipe'],
      },
    );

    let output = '';
    const collect = (stream: Readable) => {
      stream.setEncoding('utf8');
      stream.on('data', (chunk: string) => {
        output += chunk;
        if (output.length > 16_000) {
          output = output.slice(-8_000);
        }
      });
      stream.on('error', () => {
        /* a closed pipe must never fail the journey */
      });
    };
    if (child.stdout) collect(child.stdout);
    if (child.stderr) collect(child.stderr);
    child.on('error', (err: Error) => {
      output += `\nspawn error: ${err.message}`;
    });

    const deadline = Date.now() + 30_000;
    for (;;) {
      if (child.exitCode !== null) {
        lastError = `attempt ${String(attempt)}: exited with code ${String(child.exitCode)}: ${output
          .trim()
          .slice(-600)}`;
        break;
      }
      try {
        const probe = await fetchJson(`http://127.0.0.1:${String(port)}/health`, 1_500);
        if (probe.status === 200) {
          return { port, origin, process: child };
        }
      } catch {
        /* not listening yet */
      }
      if (Date.now() > deadline) {
        lastError = `attempt ${String(attempt)}: no healthy /health in 30s: ${output
          .trim()
          .slice(-600)}`;
        break;
      }
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
    child.kill('SIGKILL');
  }

  throw new Error(`the standalone bridge never started — ${lastError}`);
}

/**
 * Terminate the runner and wait for it, escalating to SIGKILL.
 *
 * The port is released only when the process is really gone, and the next journey (or
 * the second Playwright project) reserves a port for its own runner — so an unwaited
 * teardown shows up as uvicorn exiting with `address already in use`.
 */
async function stopBridge(bridge: BridgeHandle | undefined): Promise<void> {
  if (!bridge) {
    return;
  }
  const child = bridge.process;
  child.kill('SIGTERM');
  const exited = await Promise.race([
    new Promise<boolean>((resolve) => child.once('exit', () => resolve(true))),
    new Promise<boolean>((resolve) => setTimeout(() => resolve(false), 5_000)),
  ]);
  if (!exited) {
    child.kill('SIGKILL');
  }
}

/** Install a recording WebSocket in the page: inbox + waiters, so a frame can be awaited. */
async function openSocket(page: Page, url: string): Promise<void> {
  await page.evaluate(
    ({ bridgeUrl }) => {
      const w = window as unknown as { __bridge?: any };
      // `received` keeps every frame the bridge ever sent, so a journey can
      // assert on the whole conversation and not only on the frames it awaited.
      w.__bridge = { inbox: [], waiters: [], closed: null, received: [] };
      const socket = new WebSocket(bridgeUrl);
      w.__bridge.socket = socket;
      socket.onmessage = (event: MessageEvent) => {
        let frame: unknown;
        try {
          frame = JSON.parse(String(event.data));
        } catch {
          frame = { type: '__unparseable__' };
        }
        w.__bridge?.received?.push(frame);
        const waiter = w.__bridge?.waiters?.shift();
        if (waiter) {
          waiter(frame);
          return;
        }
        w.__bridge?.inbox?.push(frame);
      };
      socket.onclose = (event: CloseEvent) => {
        const w2 = window as unknown as { __bridge?: any };
        if (w2.__bridge) {
          w2.__bridge.closed = { code: event.code, reason: event.reason };
          const waiter = w2.__bridge.waiters?.shift();
          if (waiter) {
            waiter({ type: '__closed__', code: event.code, reason: event.reason });
          }
        }
      };
      socket.onerror = () => {
        /* every error surfaces as `onclose` with the bridge's close code */
      };
    },
    { bridgeUrl: url },
  );
  await page.waitForFunction(
    () => (window as unknown as { __bridge?: any }).__bridge?.socket?.readyState === 1,
    undefined,
    { timeout: FRAME_TIMEOUT_MS },
  );
}

async function sendFrame(page: Page, frame: Record<string, unknown>): Promise<void> {
  await page.evaluate((payload) => {
    const w = window as unknown as { __bridge?: any };
    w.__bridge.socket.send(JSON.stringify({ protocol_version: '1.0', ...payload }));
  }, frame);
}

async function nextFrame(page: Page): Promise<WireFrame> {
  return await page.evaluate(
    async (timeout) =>
      await new Promise<WireFrame>((resolve) => {
        const w = window as unknown as { __bridge?: any };
        const bridge = w.__bridge;
        if (!bridge) {
          resolve({ type: '__no_socket__' });
          return;
        }
        if (bridge.inbox.length > 0) {
          resolve(bridge.inbox.shift() as WireFrame);
          return;
        }
        if (bridge.closed) {
          resolve({ type: '__closed__', code: bridge.closed.code });
          return;
        }
        let settled = false;
        const timer = setTimeout(() => {
          if (!settled) {
            settled = true;
            resolve({ type: '__timeout__' });
          }
        }, timeout);
        bridge.waiters.push((frame: WireFrame) => {
          settled = true;
          clearTimeout(timer);
          resolve(frame);
        });
      }),
    FRAME_TIMEOUT_MS,
  );
}

async function framesUntil(page: Page, type: string, limit = 6): Promise<WireFrame[]> {
  const collected: WireFrame[] = [];
  for (let index = 0; index < limit; index += 1) {
    const frame = await nextFrame(page);
    collected.push(frame);
    if (frame.type === type || frame.type === '__timeout__') {
      return collected;
    }
  }
  return collected;
}

async function closeSocket(page: Page): Promise<void> {
  await page.evaluate(() => {
    const w = window as unknown as { __bridge?: any };
    w.__bridge?.socket?.close();
  });
  await page.waitForFunction(
    () => (window as unknown as { __bridge?: any }).__bridge?.socket?.readyState === 3,
    undefined,
    { timeout: FRAME_TIMEOUT_MS },
  );
}

interface PairedHandle {
  device_id: string;
  device_token: string;
  session_id: string;
}

async function heartbeat(page: Page, identity: PairedHandle, origin: string): Promise<WireFrame> {
  await sendFrame(page, {
    type: 'HEARTBEAT',
    device_id: identity.device_id,
    device_token: identity.device_token,
    userscript_version: '1.0.0',
    origin,
    state: 'READY',
  });
  return await nextFrame(page);
}

async function pair(page: Page, origin: string): Promise<PairedHandle> {
  await sendFrame(page, { type: 'PAIR_START' });
  const challenge = await nextFrame(page);
  expect(challenge.type, 'the bridge must answer PAIR_START with a one-time code').toBe(
    'PAIRING_CHALLENGE',
  );
  const code = String(challenge.code);
  expect(code).toMatch(/^[A-Z0-9]{8}$/);
  await sendFrame(page, {
    type: 'PAIR',
    code,
    origin,
    userscript_version: '1.0.0',
    terms_acknowledged: true,
  });
  const result = await nextFrame(page);
  expect(result.type, 'a valid code must pair the socket').toBe('PAIRING_RESULT');
  expect(result.ok).toBe(true);
  expect(String(result.device_id)).toMatch(/^dev_/);
  expect(String(result.device_token)).toMatch(/^devcred_/);
  expect(String(result.session_id)).toMatch(/^bses_/);
  return {
    device_id: String(result.device_id),
    device_token: String(result.device_token),
    session_id: String(result.session_id),
  };
}

test.beforeAll(async () => {
  state.bridge = await startBridge(new URL(FRONTEND_BASE).origin);
});

test.afterAll(async () => {
  await stopBridge(state.bridge);
  state.bridge = undefined;
});

test.describe('Journey 13 — standalone bridge runner', () => {
  test('an unlisted Origin never gets a WebSocket, and a lying frame loses it', async ({
    page,
  }) => {
    const bridge = state.bridge;
    expect(bridge, 'the journey must own a live bridge process').toBeTruthy();
    const foreign = `${new URL(bridge!.origin).protocol}//evil.invalid`;

    // The handshake is refused before the socket is accepted, so an unlisted page
    // learns nothing about credentials (docs/PROTOCOL.md §1).
    const refused = await handshakeStatus(bridge!.port, foreign);
    expect(refused, 'a foreign Origin must not be upgraded').toBeGreaterThanOrEqual(400);
    expect(refused).toBeLessThan(500);
    const missing = await handshakeStatus(bridge!.port);
    expect(missing, 'a missing Origin is refused just like a foreign one').toBeGreaterThanOrEqual(
      400,
    );

    // The allow-listed page connects, then lies about its own origin in a frame.
    await page.goto('/');
    await openSocket(page, `ws://127.0.0.1:${String(bridge!.port)}/ws/bridge`);
    const paired = await pair(page, bridge!.origin);
    await sendFrame(page, {
      type: 'HEARTBEAT',
      device_id: paired.device_id,
      device_token: paired.device_token,
      userscript_version: '1.0.0',
      origin: foreign,
    });
    const punished = await nextFrame(page);
    expect(punished.type, 'a mismatched frame Origin closes the socket').toBe('__closed__');
    expect(punished.code, '4403 is the documented origin close code').toBe(4403);
  });

  test('pairing, the session credential, GET_ADAPTER and bad credentials', async ({ page }) => {
    const bridge = state.bridge!;
    await page.goto('/');
    await openSocket(page, `ws://127.0.0.1:${String(bridge.port)}/ws/bridge`);

    // A pairing that denies the provider terms never registers a device.
    await sendFrame(page, { type: 'PAIR_START' });
    const challenge = await nextFrame(page);
    await sendFrame(page, {
      type: 'PAIR',
      code: challenge.code,
      origin: bridge.origin,
      userscript_version: '1.0.0',
      terms_acknowledged: false,
    });
    const refused = await nextFrame(page);
    expect(refused.type).toBe('ERROR');
    expect(refused.code).toBe('TERMS_NOT_ACKNOWLEDGED');
    expect((await nextFrame(page)).code, 'and the socket is closed').toBe(4401);

    // A device this runner never paired has no session at all, so the refusal is `4404`
    // — and the socket stays open, because a refusal is an answer and not an eviction.
    await closeSocket(page);
    await openSocket(page, `ws://127.0.0.1:${String(bridge.port)}/ws/bridge`);
    await sendFrame(page, {
      type: 'HEARTBEAT',
      device_id: 'dev_never_paired',
      device_token: 'devcred_not_a_real_device',
      userscript_version: '1.0.0',
      origin: bridge.origin,
    });
    expect((await nextFrame(page)).code, 'unknown device -> 4404').toBe(4404);

    await closeSocket(page);
    await openSocket(page, `ws://127.0.0.1:${String(bridge.port)}/ws/bridge`);
    const paired = await pair(page, bridge.origin);

    // Once the socket is bound, a guessed credential cannot hijack the session: the
    // frame is answered with `4401` and the bound tab keeps its own queue.
    await sendFrame(page, {
      type: 'HEARTBEAT',
      device_id: paired.device_id,
      device_token: 'devcred_guessed',
      userscript_version: '1.0.0',
      origin: bridge.origin,
    });
    expect((await nextFrame(page)).code, 'wrong credential -> 4401').toBe(4401);

    await closeSocket(page);
    await openSocket(page, `ws://127.0.0.1:${String(bridge.port)}/ws/bridge`);
    const ack = await heartbeat(page, paired, bridge.origin);
    expect(ack.type).toBe('HEARTBEAT_ACK');
    expect(String(ack.session_id)).toBe(paired.session_id);
    expect(ack.queue_length).toBe(0);

    // GET_ADAPTER is answered from the registry, not from the bundle's baked guide.
    await sendFrame(page, { type: 'GET_ADAPTER' });
    const guide = await nextFrame(page);
    expect(guide.type).toBe('ADAPTER');
    expect(guide.provider).toBe('mock');
    expect(String(guide.yaml)).toContain('#prompt-textarea');

    await sendFrame(page, { type: 'GET_ADAPTER', provider: 'no-such-provider' });
    const unknownProvider = await nextFrame(page);
    expect(unknownProvider.type).toBe('ERROR');
    expect(unknownProvider.code).toBe('ADAPTER_NOT_FOUND');

    // A later frame without credentials is still served from the bound session.
    await sendFrame(page, { type: 'HEARTBEAT' });
    const renewed = await nextFrame(page);
    expect(renewed.type).toBe('HEARTBEAT_ACK');
    expect(renewed.state).toBe('READY');
  });

  test('the wait queue survives a disconnect and re-pulls only unacknowledged prompts', async ({
    page,
  }) => {
    const bridge = state.bridge!;
    await page.goto('/');
    await openSocket(page, `ws://127.0.0.1:${String(bridge.port)}/ws/bridge`);
    const paired = await pair(page, bridge.origin);

    await sendFrame(page, {
      type: 'ENQUEUE',
      prompt: 'first queued prompt',
      idempotency_key: `j13-a-${String(Date.now())}`,
    });
    const pushed = await framesUntil(page, 'SEND_MESSAGE');
    const manifest = pushed.find((frame) => frame.type === 'PENDING');
    expect(manifest?.queue_length, 'one prompt is waiting after the push').toBe(1);
    const firstPush = pushed[pushed.length - 1];
    expect(firstPush.type).toBe('SEND_MESSAGE');
    const firstRequestId = String(firstPush.request_id);
    expect(firstPush.prompt).toBe('first queued prompt');
    expect(firstPush.selector).toBe('#prompt-textarea');

    await sendFrame(page, {
      type: 'ENQUEUE',
      prompt: 'second queued prompt',
      idempotency_key: `j13-b-${String(Date.now())}`,
    });
    const queuedBehind = await nextFrame(page);
    expect(queuedBehind.type).toBe('PENDING');
    expect(queuedBehind.queue_length, 'the second prompt waits its turn').toBe(2);
    expect(JSON.stringify(queuedBehind), 'a manifest never carries prompt text').not.toContain(
      'queued prompt',
    );

    // The tab loses its socket without acknowledging what it was handed.
    await closeSocket(page);
    await openSocket(page, `ws://127.0.0.1:${String(bridge.port)}/ws/bridge`);
    const reconnected = await heartbeat(page, paired, bridge.origin);
    expect(reconnected.queue_length, 'the queue survived the disconnect').toBe(2);
    const replayed = await nextFrame(page);
    expect(replayed.type, 'the unacknowledged prompt is re-pulled on reconnect').toBe(
      'SEND_MESSAGE',
    );
    expect(replayed.request_id, 'the same request, not a resubmit').toBe(firstRequestId);
    expect(replayed.replayed).toBe(true);
    expect(replayed.attempt).toBe(2);

    // ACKing stops the replay; answering releases the next queued prompt.
    await sendFrame(page, { type: 'ACK', request_id: firstRequestId });
    await sendFrame(page, {
      type: 'RESPONSE',
      response: {
        request_id: firstRequestId,
        status: 'completed',
        content: 'answer one',
        duration_ms: 12,
      },
    });
    const released = await nextFrame(page);
    expect(released.type, 'answering the head releases the next prompt').toBe('SEND_MESSAGE');
    expect(released.prompt).toBe('second queued prompt');
    await sendFrame(page, {
      type: 'RESPONSE',
      response: { request_id: released.request_id, status: 'completed', content: 'answer two' },
    });
    await sendFrame(page, { type: 'PULL' });
    const drained = await nextFrame(page);
    expect(drained.type).toBe('PENDING');
    expect(drained.queue_length, 'the tab queue is empty again').toBe(0);
    expect(drained.prompts).toEqual([]);

    const health = await fetchJson(`http://127.0.0.1:${String(bridge.port)}/health`);
    expect(health.status).toBe(200);
    expect(JSON.parse(health.body).queue_depth, 'the drained queue is visible to the runbook').toBe(
      0,
    );
  });

  test('prompts, replies and page text never reach the frames or the logs', async ({ page }) => {
    const bridge = state.bridge!;
    const marker = `leak-${randomBytes(6).toString('hex')}`;
    await page.goto('/');
    await openSocket(page, `ws://127.0.0.1:${String(bridge.port)}/ws/bridge`);
    const paired = await pair(page, bridge.origin);
    expect(paired.session_id).toBeTruthy();

    await sendFrame(page, {
      type: 'ENQUEUE',
      prompt: `write ${marker} into the page`,
      idempotency_key: `j13-secret-${String(Date.now())}`,
    });
    const pushed = await framesUntil(page, 'SEND_MESSAGE');
    const request = pushed[pushed.length - 1];
    expect(request.type).toBe('SEND_MESSAGE');

    // Everything the page reports back is untrusted input.
    for (const frame of [
      { type: 'ADAPTER_BROKEN', request_id: request.request_id, reason: `selector ${marker}` },
      { type: 'EVENT', request_id: request.request_id, code: 'RATE_LIMITED', detail: marker },
      { type: 'PAGE_STATE', state: 'generating', generating: true, title: `Chat ${marker}` },
      { type: 'LOG', level: 'error', message: `token=${marker}` },
    ]) {
      await sendFrame(page, frame);
    }
    await sendFrame(page, { type: 'HEARTBEAT' });
    const alive = await nextFrame(page);
    expect(alive.type, 'redaction never breaks the connection').toBe('HEARTBEAT_ACK');
    expect(JSON.stringify(alive), 'the ack echoes no page text').not.toContain(marker);

    // The answer is the most sensitive text in the protocol: the page sends it
    // in `RESPONSE`, and the bridge must never send it back — not to the page
    // that produced it and not to the operational log (docs/PROTOCOL.md §10).
    const replyMarker = `reply-${randomBytes(6).toString('hex')}`;
    await sendFrame(page, {
      type: 'RESPONSE',
      response: {
        request_id: request.request_id,
        status: 'completed',
        content: `the answer is ${replyMarker}`,
        duration_ms: 7,
      },
    });
    await sendFrame(page, { type: 'HEARTBEAT' });
    const settled = await nextFrame(page);
    expect(settled.type).toBe('HEARTBEAT_ACK');
    const received = await page.evaluate(
      () => (window as unknown as { __bridge?: any }).__bridge?.received ?? [],
    );
    expect(
      JSON.stringify(received),
      'the answer is never echoed back to the page that produced it',
    ).not.toContain(replyMarker);

    const logs = await fetchJson(`http://127.0.0.1:${String(bridge.port)}/diagnostics/logs`);
    expect(logs.status).toBe(200);
    const payload = JSON.parse(logs.body) as { logs: Array<Record<string, unknown>> };
    expect(payload.logs.length, 'the runbook tail must carry events').toBeGreaterThan(0);
    expect(payload.logs.some((entry) => entry.event === 'prompt.queued')).toBe(true);
    expect(
      payload.logs.some((entry) => entry.event === 'adapter.broken'),
      'the adapter failure is logged by id only',
    ).toBe(true);
    expect(
      payload.logs.some((entry) => entry.event === 'client.error' && entry.response_length),
      'a client log line is recorded as a length, not as text',
    ).toBe(true);
    expect(
      payload.logs.some((entry) => entry.event === 'response.received' && entry.response_length),
      'a reply is recorded as a length, not as text',
    ).toBe(true);
    expect(logs.body, 'no prompt, page or log text is ever logged').not.toContain(marker);
    expect(logs.body, 'no reply text is ever logged').not.toContain(replyMarker);
  });
});
