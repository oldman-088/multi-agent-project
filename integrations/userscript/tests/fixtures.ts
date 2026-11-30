// Shared jsdom fixtures for the userscript tests.
//
// Every fixture is the *real* mock provider markup structure — the selectors come
// from `adapters/mock.yaml` (loaded from disk, not restated here), so a selector edit
// in the adapter is visible to every test instead of silently diverging.

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadAdapterFromYaml, type ProviderAdapter } from '../src/core/adapter';
import type { SocketLike } from '../src/core/bridge-client';

const here = dirname(fileURLToPath(import.meta.url));

export function readAdapterYaml(provider = 'mock'): string {
  return readFileSync(join(here, '..', 'adapters', `${provider}.yaml`), 'utf8');
}

export function mockAdapter(provider = 'mock'): ProviderAdapter {
  return loadAdapterFromYaml(readAdapterYaml(provider), 1);
}

/** The mock provider page, verbatim in structure (ids/classes matter, not styling). */
export const MOCK_PAGE_HTML = `
<main id="mock-shell">
  <header>
    <h1>Mock AI Provider</h1>
    <select id="repo-select"><option value="oldman-088/multi-agent-project" selected>repo</option></select>
    <select id="failure-select" name="failure">
      <option value="">none</option>
      <option value="layout_change">layout change</option>
      <option value="timeout">timeout</option>
      <option value="error">error message</option>
      <option value="session_expired">session expired</option>
      <option value="rate_limited">rate limited</option>
      <option value="tool_limit">tool-call limit</option>
      <option value="manual_verification">manual verification</option>
      <option value="captcha">captcha challenge</option>
      <option value="login_wall">login wall</option>
      <option value="terms_prompt">terms prompt</option>
      <option value="page_reload">page reload mid-stream</option>
    </select>
  </header>
  <section id="transcript"><article class="assistant-reply" id="assistant-reply" data-role="assistant"></article></section>
  <div class="generating-spinner" id="generating-spinner" hidden>Generating…</div>
  <div class="session-expired-banner" id="session-expired-banner" hidden>expired</div>
  <div class="rate-limit-banner" id="rate-limit-banner" hidden>rate limited</div>
  <div class="tool-limit-banner" id="tool-limit-banner" hidden>tool limit</div>
  <div class="error-banner" id="error-banner" hidden>error</div>
  <div class="manual-verification-wall" id="manual-verification-wall" hidden>verify</div>
  <div class="login-wall" id="login-wall" hidden>login</div>
  <div class="captcha-challenge" id="captcha-challenge" hidden>captcha</div>
  <div class="terms-prompt" id="terms-prompt" hidden>terms</div>
  <footer>
    <textarea id="prompt-textarea"></textarea>
    <button id="send-button" type="button">Send</button>
    <button id="stop-button" type="button" hidden>Stop</button>
  </footer>
  <section id="agent-mode" hidden>
    <button id="keep-working-btn" type="button" hidden>Keep working</button>
    <button id="create-pr-btn" type="button" hidden>Create PR</button>
    <output id="pr-output" hidden></output>
  </section>
</main>
`;

export function renderMockPage(): void {
  document.body.innerHTML = MOCK_PAGE_HTML;
}

/** The mock provider's own behaviour script (`integrations/mock-provider/mock.js`). */
export function readMockProviderScript(): string {
  return readFileSync(join(here, '..', '..', 'mock-provider', 'mock.js'), 'utf8');
}

/**
 * Load the *real* mock provider script into the page.
 *
 * The agent-mode commands act on a provider UI, so the tests drive the provider
 * that ships with the repository instead of a re-implementation of it: the
 * keep-working control reveals the PR control, and the PR control publishes the
 * pull-request URL. That keeps the adapter and the page honest with each other.
 *
 * The page must already be rendered: the script attaches its listeners on load.
 */
export function loadMockProvider(): void {
  const script = readMockProviderScript();
  // The script is an IIFE that only touches `document` and `window`.
  new Function(script).call(window);
}

/** Show/hide one of the mock banners without touching the rest of the page. */
export function show(id: string): void {
  const node = document.getElementById(id);
  if (node) node.hidden = false;
}

export function hide(id: string): void {
  const node = document.getElementById(id);
  if (node) node.hidden = true;
}

/** A WebSocket double that records sent frames and lets the test drive events. */
export class FakeSocket implements SocketLike {
  static instances: FakeSocket[] = [];
  readonly url: string;
  readyState = 0;
  sent: string[] = [];
  closed: { code?: number; reason?: string } | null = null;
  private listeners = new Map<string, ((event: unknown) => void)[]>();

  constructor(url: string) {
    this.url = url;
    FakeSocket.instances.push(this);
  }

  send(data: string): void {
    if (this.readyState !== 1) throw new Error('socket is not open');
    this.sent.push(data);
  }

  close(code?: number, reason?: string): void {
    this.closed = { code, reason };
    this.readyState = 3;
  }

  addEventListener(type: string, listener: (event: never) => void): void {
    const list = this.listeners.get(type) ?? [];
    list.push(listener as (event: unknown) => void);
    this.listeners.set(type, list);
  }

  dispatch(type: string, event: unknown = {}): void {
    for (const listener of this.listeners.get(type) ?? []) listener(event);
  }

  /** Simulate a successful open, then collect the frames sent afterwards. */
  open(): void {
    this.readyState = 1;
    this.dispatch('open');
  }

  /** Deliver a bridge frame (object or raw string). */
  deliver(frame: unknown): void {
    this.dispatch('message', { data: typeof frame === 'string' ? frame : JSON.stringify(frame) });
  }

  /** Simulate the bridge closing the socket. */
  serverClose(code: number, reason = ''): void {
    this.readyState = 3;
    this.dispatch('close', { code, reason });
  }

  frames(): Record<string, unknown>[] {
    return this.sent.map((raw) => JSON.parse(raw) as Record<string, unknown>);
  }

  framesOfType(type: string): Record<string, unknown>[] {
    return this.frames().filter((frame) => frame.type === type);
  }

  static reset(): void {
    FakeSocket.instances = [];
  }

  static latest(): FakeSocket {
    const socket = FakeSocket.instances[FakeSocket.instances.length - 1];
    if (!socket) throw new Error('no FakeSocket was constructed');
    return socket;
  }
}

/** Minimal storage double backed by a Map. */
export function memoryStorage(initial: Record<string, string> = {}) {
  const map = new Map(Object.entries(initial));
  return {
    get: (key: string, fallback: string) => map.get(key) ?? fallback,
    set: (key: string, value: string) => map.set(key, value),
    dump: () => Object.fromEntries(map),
  };
}

/** Flush pending microtasks and timers. */
export async function flush(times = 1): Promise<void> {
  for (let i = 0; i < times; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}
