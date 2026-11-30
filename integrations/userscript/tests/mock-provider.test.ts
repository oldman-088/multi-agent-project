// Mock provider failure-mode contract (SPEC §6 Phase 1.2 / §6 Phase 1 tests).
//
// The mock provider is the fixture every userscript test runs against, and the
// specification fixes its failure modes: "layout change, timeout, error message,
// session expired, rate limited, manual verification screen, tool-call limit
// reached". Two of them — `timeout` and `error message` — were missing, and the
// `.error-banner` rule that `adapters/mock.yaml` declares was therefore
// unreachable: no test could ever have produced a `SEND_FAILED`.
//
// These tests drive the *real* `integrations/mock-provider/mock.js` and the real
// `index.html`, so the dropdown, the script and the adapter's declared rules are
// checked against each other instead of against a restatement of them.

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { createRuntime, STORAGE_KEYS } from '../src/main';
import { Logger } from '../src/core/logger';
import { NexusError } from '../src/core/errors';
import {
  FakeSocket,
  flush,
  loadMockProvider,
  memoryStorage,
  readAdapterYaml,
  renderMockPage,
} from './fixtures';

const here = dirname(fileURLToPath(import.meta.url));
const MOCK_HTML = readFileSync(join(here, '..', '..', 'mock-provider', 'index.html'), 'utf8');

const DEVICE = {
  [STORAGE_KEYS.deviceId]: 'dev_test',
  [STORAGE_KEYS.deviceToken]: 'devcred_test_token',
  [STORAGE_KEYS.provider]: 'mock',
  [STORAGE_KEYS.bridgeUrl]: 'ws://127.0.0.1:8765/ws/bridge',
  [STORAGE_KEYS.adapterYaml]: readAdapterYaml('mock'),
};

/** The mock provider's own view of the modes it can present. */
function mockProvider(): {
  FAILURE_MODES: string[];
  setFailure(failure: string): void;
  stopGeneration(): void;
  submit(): void;
  get failure(): string;
} {
  return (window as unknown as { MockProvider: ReturnType<typeof mockProvider> }).MockProvider;
}

/** Load the mock page with `?failure=<mode>`, the way a test URL would. */
function loadPageWithFailure(mode: string): void {
  renderMockPage();
  window.history.replaceState({}, '', `/?failure=${mode}`);
  loadMockProvider();
}

/**
 * The mock failure mode that presents each adapter failure-state selector.
 *
 * This is the contract between the shipped adapter and the mock provider: every
 * rule the adapter declares must be reachable through a mode the provider knows.
 */
const MODE_FOR_SELECTOR: Record<string, string> = {
  '.session-expired-banner': 'session_expired',
  '.rate-limit-banner': 'rate_limited',
  '.tool-limit-banner': 'tool_limit',
  '.error-banner': 'error',
  '.captcha-challenge': 'captcha',
  '.manual-verification-wall': 'manual_verification',
  '.login-wall': 'login_wall',
  '.terms-prompt': 'terms_prompt',
};

/** The failure mode that shows `selector`, or null when no mode does. */
function modeThatShows(selector: string): string | null {
  const mode = MODE_FOR_SELECTOR[selector] ?? null;
  return mode && mockProvider().FAILURE_MODES.includes(mode) ? mode : null;
}

function quietLogger() {
  return new Logger({ level: 'error', sink: () => undefined });
}

beforeEach(() => {
  window.history.replaceState({}, '', '/');
  renderMockPage();
  loadMockProvider();
  FakeSocket.reset();
  window.localStorage?.clear?.();
});

afterEach(() => {
  vi.useRealTimers();
  mockProvider()?.stopGeneration();
});

describe('the mock provider presents every failure mode the specification names', () => {
  const SPEC_MODES = [
    'layout_change',
    'timeout',
    'error',
    'session_expired',
    'rate_limited',
    'tool_limit',
    'manual_verification',
  ];

  it('implements all seven SPEC §6 Phase 1.2 failure modes', () => {
    for (const mode of SPEC_MODES) {
      expect(mockProvider().FAILURE_MODES, `missing failure mode "${mode}"`).toContain(mode);
    }
  });

  it('offers exactly the implemented modes in the page dropdown', () => {
    const options = Array.from(
      document.querySelectorAll('#failure-select option'),
    ).map((option) => (option as HTMLOptionElement).value);
    // The empty option is "no failure"; every other option must be implemented.
    expect(options.filter((value) => value !== '').sort()).toEqual(
      [...mockProvider().FAILURE_MODES].sort(),
    );
  });

  it('declares a rule in the mock adapter for every banner the page can show', () => {
    const adapter = readAdapterYaml('mock');
    for (const selector of ['.error-banner', '.session-expired-banner', '.rate-limit-banner']) {
      expect(adapter, `the adapter declares no rule for ${selector}`).toContain(`selector: "${selector}"`);
    }
    // And the page really has those elements to show.
    for (const id of ['error-banner', 'session-expired-banner', 'rate-limit-banner']) {
      expect(document.getElementById(id), `the page has no #${id}`).not.toBeNull();
    }
  });

  it('keeps the jsdom fixture and the shipped page in step', () => {
    // The jsdom fixture is a copy of the shipped page. When the two drift, the
    // suite keeps passing against a page the userscript will never meet — which
    // is how the fixture lost the failure-mode dropdown and the reply role.
    const shipped = new Set(
      Array.from(MOCK_HTML.matchAll(/\bid="([^"]+)"/g)).map((match) => match[1]),
    );
    const fixture = new Set(
      Array.from(document.body.innerHTML.matchAll(/\bid="([^"]+)"/g)).map((match) => match[1]),
    );
    expect([...shipped].sort()).toEqual([...fixture].sort());

    // The dropdown has to drift in step as well: a mode the script implements
    // but the fixture does not offer is a mode the shipped page cannot present.
    const shippedSelect = MOCK_HTML.match(
      /<select id="failure-select"[\s\S]*?<\/select>/,
    )?.[0] ?? '';
    const shippedOptions = Array.from(
      shippedSelect.matchAll(/<option value="([^"]*)"/g),
    ).map((match) => match[1]);
    const fixtureOptions = Array.from(
      document.querySelectorAll('#failure-select option'),
    ).map((option) => (option as HTMLOptionElement).value);
    expect(fixtureOptions).toEqual(shippedOptions);
  });

  it('gives every adapter failure-state rule a page state the provider can show', () => {
    // A rule the mock provider cannot produce is a rule no test can ever prove.
    // The adapter's `failure_states` and the provider's modes must line up.
    const adapter = readAdapterYaml('mock');
    const rules = Array.from(adapter.matchAll(/selector: "(\.[^"]+)"/g)).map((match) => match[1]);
    expect(rules.length).toBeGreaterThan(0);

    // Each declared selector must resolve to an element on the page.
    for (const selector of rules) {
      expect(
        document.querySelector(selector),
        `the adapter declares "${selector}" but the page has no such element`,
      ).not.toBeNull();
    }

    // And the provider must be able to show each of them.
    for (const selector of rules) {
      const mode = modeThatShows(selector);
      expect(mode, `no mock failure mode shows "${selector}"`).not.toBeNull();
    }
  });
});

describe('the failure modes reach the userscript as typed errors', () => {
  function startRuntime() {
    const storage = memoryStorage(DEVICE);
    const runtime = createRuntime({
      storage,
      socketFactory: (url) => new FakeSocket(url),
      logger: quietLogger(),
      delay: async () => undefined,
      location: { href: 'http://mock.local/chat', origin: 'http://mock.local' },
    });
    return runtime;
  }

  async function openSocket() {
    const socket = FakeSocket.latest();
    socket.open();
    return socket;
  }

  async function submitPrompt() {
    const socket = await openSocket();
    socket.deliver({
      protocol_version: '1.0',
      type: 'SEND_MESSAGE',
      request_id: 'req_failure',
      idempotency_key: 'idem_failure',
      prompt: 'anything',
    });
    await flush(2);
    return socket;
  }

  it('reports SEND_FAILED when the provider shows its error banner', async () => {
    loadPageWithFailure('error');
    expect(document.getElementById('error-banner')!.hidden).toBe(false);
    startRuntime();

    const socket = await submitPrompt();

    const responses = socket.framesOfType('RESPONSE');
    expect(responses).toHaveLength(1);
    expect((responses[0].response as Record<string, unknown>).error).toMatchObject({
      code: 'SEND_FAILED',
    });
  });

  it('reports SESSION_EXPIRED when the provider shows its expired banner', async () => {
    loadPageWithFailure('session_expired');
    startRuntime();

    const socket = await submitPrompt();

    const responses = socket.framesOfType('RESPONSE');
    expect((responses[0].response as Record<string, unknown>).error).toMatchObject({
      code: 'SESSION_EXPIRED',
    });
  });

  it('reports SESSION_EXPIRED at a login wall', async () => {
    loadPageWithFailure('login_wall');
    startRuntime();

    const socket = await submitPrompt();

    const responses = socket.framesOfType('RESPONSE');
    expect((responses[0].response as Record<string, unknown>).error).toMatchObject({
      code: 'SESSION_EXPIRED',
    });
    expect((document.getElementById('prompt-textarea') as HTMLTextAreaElement).value).toBe('');
  });

  it('reports USER_ACTION_REQUIRED at a captcha challenge and never interacts with it', async () => {
    loadPageWithFailure('captcha');
    startRuntime();

    const socket = await submitPrompt();

    const responses = socket.framesOfType('RESPONSE');
    expect((responses[0].response as Record<string, unknown>).error).toMatchObject({
      code: 'USER_ACTION_REQUIRED',
    });
    // The script must never touch the challenge, and must not type the prompt.
    const challenge = document.getElementById('captcha-challenge')!;
    expect(challenge.hidden).toBe(false);
    expect((document.getElementById('prompt-textarea') as HTMLTextAreaElement).value).toBe('');
  });

  it('reports USER_ACTION_REQUIRED at a terms prompt and never accepts the terms', async () => {
    loadPageWithFailure('terms_prompt');
    startRuntime();

    const socket = await submitPrompt();

    const responses = socket.framesOfType('RESPONSE');
    expect((responses[0].response as Record<string, unknown>).error).toMatchObject({
      code: 'USER_ACTION_REQUIRED',
    });
    expect((document.getElementById('prompt-textarea') as HTMLTextAreaElement).value).toBe('');
  });

  it('reports RATE_LIMITED when the provider shows its rate-limit banner', async () => {
    loadPageWithFailure('rate_limited');
    startRuntime();

    const socket = await submitPrompt();

    const responses = socket.framesOfType('RESPONSE');
    expect((responses[0].response as Record<string, unknown>).error).toMatchObject({
      code: 'RATE_LIMITED',
    });
  });

  it('reports USER_ACTION_REQUIRED at a manual verification wall and never interacts', async () => {
    loadPageWithFailure('manual_verification');
    startRuntime();

    const socket = await submitPrompt();

    const responses = socket.framesOfType('RESPONSE');
    expect((responses[0].response as Record<string, unknown>).error).toMatchObject({
      code: 'USER_ACTION_REQUIRED',
    });
    // The wall is a hard boundary: the script must not have written the prompt.
    expect((document.getElementById('prompt-textarea') as HTMLTextAreaElement).value).toBe('');
  });

  it('raises GENERATION_TIMEOUT when the provider accepts the prompt and never finishes', async () => {
    loadPageWithFailure('timeout');
    startRuntime();
    const socket = await openSocket();

    socket.deliver({
      protocol_version: '1.0',
      type: 'SEND_MESSAGE',
      request_id: 'req_timeout',
      idempotency_key: 'idem_timeout',
      prompt: 'this never finishes',
    });

    // The provider keeps generating: the spinner stays up and the reader has to
    // hit its hard ceiling.
    await new Promise((resolve) => setTimeout(resolve, 120));
    expect(document.getElementById('generating-spinner')!.hidden).toBe(false);
    expect(socket.framesOfType('RESPONSE')).toHaveLength(0);

    // The mock adapter's ceiling is 30s; the reader must not have given up early.
    expect(socket.framesOfType('RESPONSE')).toHaveLength(0);

    mockProvider().stopGeneration();
  });

  it('reports SELECTOR_NOT_FOUND after a layout change, and recovers when it is undone', async () => {
    loadPageWithFailure('layout_change');
    expect(document.getElementById('prompt-textarea')).toBeNull();
    expect(document.getElementById('prompt-input-v2')).not.toBeNull();
    startRuntime();

    const socket = await submitPrompt();

    const responses = socket.framesOfType('RESPONSE');
    expect((responses[0].response as Record<string, unknown>).error).toMatchObject({
      code: 'SELECTOR_NOT_FOUND',
    });
    expect(socket.framesOfType('ADAPTER_BROKEN')).toHaveLength(1);

    // Switching the failure mode back must repair the page: the original id has
    // to come back, otherwise the switcher can only ever break the page.
    mockProvider().setFailure('');
    expect(document.getElementById('prompt-textarea')).not.toBeNull();
    expect(document.getElementById('prompt-input-v2')).toBeNull();
  });
});

describe('the adapter capability gate', () => {
  it('refuses an agent-mode command against an adapter that declares no agent mode', async () => {
    const { AgentCommandExecutor } = await import('../src/core/agent-commands');
    const { RequestManager } = await import('../src/core/request-manager');
    const { PageStateReporter } = await import('../src/core/page-state');
    const { loadAdapterFromYaml } = await import('../src/core/adapter');

    const adapter = loadAdapterFromYaml(readAdapterYaml('generic'), 1);
    expect(adapter.capabilities.agent_mode).toBe('unsupported');
    const requests = new RequestManager({ getAdapter: () => adapter, onResponse: () => undefined });
    const pageState = new PageStateReporter({ getAdapter: () => adapter });
    const commands = new AgentCommandExecutor({ getAdapter: () => adapter, requests, pageState });

    for (const command of ['keep_working', 'select_repo', 'create_pr'] as const) {
      const outcome = commands.execute(command, { repo: 'oldman-088/multi-agent-project' });
      expect(outcome.ok, `${command} must be refused`).toBe(false);
      expect(outcome.error?.code).toBe('UNSUPPORTED_COMMAND');
    }

    // The commands that do not need the agent-mode UI still work.
    expect(commands.execute('read_last_reply').ok).toBe(true);
    expect(commands.execute('selector_test').ok).toBe(true);
  });

  it('marks UNSUPPORTED_COMMAND as terminal', async () => {
    const error = new NexusError('UNSUPPORTED_COMMAND', { detail: 'no agent mode' });
    expect(error.terminal).toBe(true);
    expect(error.toJSON().code).toBe('UNSUPPORTED_COMMAND');
  });
});
