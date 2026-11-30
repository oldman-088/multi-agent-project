// Agent-mode command tests (SPEC §6 Phase 1.3 "agent-mode commands work", §4.4).
//
// Two layers are covered here:
//
//   1. The executor itself, driven against the *real* mock provider script
//      (`integrations/mock-provider/mock.js`), so the keep-working control really
//      reveals the PR control and the PR control really publishes the URL. That is
//      what makes `adapters/mock.yaml` and the page honest with each other.
//   2. The wire: an `AGENT_COMMAND` frame from the bridge must produce exactly one
//      `AGENT_COMMAND_RESULT` frame, and a malformed frame must be refused without
//      touching the page.
//
// The hard safety boundary is checked as well: a verification wall must stop every
// mutating command, while the read-only commands stay available.

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { AGENT_COMMANDS, AgentCommandExecutor } from '../src/core/agent-commands';
import { NexusError } from '../src/core/errors';
import { Logger } from '../src/core/logger';
import { PageStateReporter } from '../src/core/page-state';
import { RequestManager } from '../src/core/request-manager';
import { validateInboundFrame } from '../src/security/schema';
import { createRuntime, STORAGE_KEYS } from '../src/main';
import {
  FakeSocket,
  flush,
  loadMockProvider,
  memoryStorage,
  mockAdapter,
  readAdapterYaml,
  renderMockPage,
} from './fixtures';

const here = dirname(fileURLToPath(import.meta.url));
const MOCK_PAGE = readFileSync(join(here, '..', '..', 'mock-provider', 'index.html'), 'utf8');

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

/** An executor wired to the mock page, with the real provider script loaded. */
function buildExecutor() {
  const adapter = mockAdapter();
  const responses: unknown[] = [];
  const requests = new RequestManager({
    getAdapter: () => adapter,
    logger: quietLogger(),
    onResponse: (response) => responses.push(response),
  });
  const pageState = new PageStateReporter({ getAdapter: () => adapter });
  const commands = new AgentCommandExecutor({
    getAdapter: () => adapter,
    requests,
    pageState,
  });
  return { commands, requests, pageState, responses };
}

/** Put the page in the state it reaches after a finished generation. */
function afterGeneration(): void {
  document.getElementById('agent-mode')!.hidden = false;
  document.getElementById('keep-working-btn')!.hidden = false;
}

beforeEach(() => {
  renderMockPage();
  loadMockProvider();
  FakeSocket.reset();
  window.localStorage?.clear?.();
});

afterEach(() => {
  vi.useRealTimers();
});

describe('the mock adapter matches the real mock provider page', () => {
  it('resolves every declared selector in integrations/mock-provider/index.html', () => {
    document.body.innerHTML = MOCK_PAGE;
    const adapter = mockAdapter();
    for (const [name, selector] of Object.entries(adapter.selectors)) {
      if (!selector) continue;
      expect(
        document.querySelector(selector),
        `adapter selector "${name}" (${selector}) does not match the mock provider page`,
      ).not.toBeNull();
    }
    for (const selector of adapter.stop_selectors) {
      expect(document.querySelector(selector)).not.toBeNull();
    }
  });

  it('declares every agent-mode control the command executor needs', () => {
    const adapter = mockAdapter();
    expect(adapter.selectors.stop).toBeTruthy();
    expect(adapter.selectors.keep_working_button).toBeTruthy();
    expect(adapter.selectors.pr_button).toBeTruthy();
    expect(adapter.selectors.repository_selector).toBeTruthy();
    expect(adapter.capabilities.agent_mode).toBe('supported');
  });
});

describe('the agent-mode executor', () => {
  it('knows exactly the nine commands the bridge protocol defines', () => {
    expect([...AGENT_COMMANDS]).toEqual([
      'new_session',
      'submit',
      'keep_working',
      'stop',
      'read_last_reply',
      'selector_test',
      'select_repo',
      'create_pr',
      'close_feedback',
    ]);
  });

  it('clicks the provider’s keep-working control and reaches the PR-ready state', () => {
    const { commands } = buildExecutor();
    afterGeneration();

    const outcome = commands.execute('keep_working');

    expect(outcome.ok).toBe(true);
    expect(outcome.error).toBeNull();
    expect(document.getElementById('create-pr-btn')!.hidden).toBe(false);
    expect(outcome.state).toBe('pr_ready');
  });

  it('creates the pull request through the page and returns the published URL', () => {
    const { commands } = buildExecutor();
    afterGeneration();
    commands.execute('keep_working');

    const outcome = commands.execute('create_pr');

    expect(outcome.ok).toBe(true);
    expect(outcome.data.pr_url).toBe(
      'https://github.com/oldman-088/multi-agent-project/pull/1',
    );
    expect(document.getElementById('pr-output')!.textContent).toContain('/pull/1');
  });

  it('selects the repository through the page’s own select control', () => {
    const { commands } = buildExecutor();
    const select = document.getElementById('repo-select') as HTMLSelectElement;
    select.insertAdjacentHTML('beforeend', '<option value="oldman-088/other">other</option>');
    const changes: string[] = [];
    select.addEventListener('change', () => changes.push(select.value));

    const outcome = commands.execute('select_repo', { repo: 'oldman-088/other' });

    expect(outcome.ok).toBe(true);
    expect(select.value).toBe('oldman-088/other');
    expect(changes).toEqual(['oldman-088/other']);
  });

  it('refuses a repository the page does not offer', () => {
    const { commands } = buildExecutor();
    const outcome = commands.execute('select_repo', { repo: 'oldman-088/nope' });
    expect(outcome.ok).toBe(false);
    expect(outcome.error?.code).toBe('SEND_FAILED');
  });

  it('reads the last reply the provider produced', () => {
    const { commands } = buildExecutor();
    document.getElementById('assistant-reply')!.textContent = 'the streamed answer';
    const outcome = commands.execute('read_last_reply');
    expect(outcome.ok).toBe(true);
    expect(outcome.data.reply).toBe('the streamed answer');
  });

  it('clears the reply when a new session starts', () => {
    const { commands } = buildExecutor();
    document.getElementById('assistant-reply')!.textContent = 'the previous answer';
    const outcome = commands.execute('new_session');
    expect(outcome.ok).toBe(true);
    expect(document.getElementById('assistant-reply')!.textContent).toBe('');
  });

  it('reports every adapter selector with its presence and visibility', () => {
    const { commands } = buildExecutor();
    const outcome = commands.execute('selector_test');
    const selectors = outcome.data.selectors as Record<string, { found: boolean; active: boolean }>;

    expect(outcome.ok).toBe(true);
    expect(outcome.data.ok).toBe(true);
    expect(selectors.input.found).toBe(true);
    expect(selectors.input.active).toBe(true);
    // The keep-working control exists but is hidden until a generation finishes.
    expect(selectors.keep_working_button.found).toBe(true);
    expect(selectors.keep_working_button.active).toBe(false);
  });

  it('fails the selector test when the provider redesigns its input', () => {
    const { commands } = buildExecutor();
    document.getElementById('prompt-textarea')?.setAttribute('id', 'prompt-input-v2');
    const outcome = commands.execute('selector_test');
    const selectors = outcome.data.selectors as Record<string, { found: boolean }>;
    expect(outcome.data.ok).toBe(false);
    expect(selectors.input.found).toBe(false);
  });

  it('reports SELECTOR_NOT_FOUND when a control the adapter declares is gone', () => {
    const { commands } = buildExecutor();
    afterGeneration();
    document.getElementById('keep-working-btn')?.remove();

    const outcome = commands.execute('keep_working');

    expect(outcome.ok).toBe(false);
    expect(outcome.error?.code).toBe('SELECTOR_NOT_FOUND');
    // The reason names the selector role, never the page's markup.
    expect(outcome.error?.message).not.toContain('keep-working-btn');
  });

  it('refuses an unknown command without touching the page', () => {
    const { commands } = buildExecutor();
    afterGeneration();
    const outcome = commands.execute('delete_everything');
    expect(outcome.ok).toBe(false);
    expect(outcome.error?.code).toBe('SEND_FAILED');
    expect(document.getElementById('create-pr-btn')!.hidden).toBe(true);
  });

  it('throws a typed error when run directly instead of returning an outcome', () => {
    const { commands } = buildExecutor();
    expect(() => commands.run('keep_working')).toThrow(NexusError);
    try {
      commands.run('keep_working');
    } catch (error) {
      expect((error as NexusError).code).toBe('SELECTOR_NOT_FOUND');
    }
  });
});

describe('the verification wall is a hard boundary', () => {
  it('blocks every mutating command and never clicks the wall', () => {
    const { commands } = buildExecutor();
    afterGeneration();
    document.getElementById('manual-verification-wall')!.hidden = false;

    for (const command of ['keep_working', 'create_pr', 'select_repo', 'new_session'] as const) {
      const outcome = commands.execute(command, { repo: 'oldman-088/multi-agent-project' });
      expect(outcome.ok, `${command} must be refused`).toBe(false);
      expect(outcome.error?.code).toBe('USER_ACTION_REQUIRED');
    }
    expect(document.getElementById('create-pr-btn')!.hidden).toBe(true);
  });

  it('still allows the read-only commands the bridge permits while waiting', () => {
    const { commands } = buildExecutor();
    document.getElementById('manual-verification-wall')!.hidden = false;
    document.getElementById('assistant-reply')!.textContent = 'partial answer';

    const reply = commands.execute('read_last_reply');
    const test = commands.execute('selector_test');

    expect(reply.ok).toBe(true);
    expect(reply.data.reply).toBe('partial answer');
    expect(test.ok).toBe(true);
  });
});

describe('the agent-mode wire protocol', () => {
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

  it('answers an AGENT_COMMAND frame with exactly one result frame', async () => {
    startRuntime();
    const socket = await openSocket();
    afterGeneration();

    socket.deliver({
      protocol_version: '1.0',
      type: 'AGENT_COMMAND',
      command_id: 'cmd_1',
      command: 'keep_working',
    });

    const results = socket.framesOfType('AGENT_COMMAND_RESULT');
    expect(results).toHaveLength(1);
    expect(results[0]).toMatchObject({
      command_id: 'cmd_1',
      command: 'keep_working',
      ok: true,
      state: 'pr_ready',
    });
    expect(document.getElementById('create-pr-btn')!.hidden).toBe(false);
  });

  it('reports a failed command with its typed code instead of staying silent', async () => {
    startRuntime();
    const socket = await openSocket();

    socket.deliver({
      protocol_version: '1.0',
      type: 'AGENT_COMMAND',
      command_id: 'cmd_2',
      command: 'create_pr',
    });

    const results = socket.framesOfType('AGENT_COMMAND_RESULT');
    expect(results).toHaveLength(1);
    expect(results[0].ok).toBe(false);
    expect((results[0].error as Record<string, string>).code).toBe('SELECTOR_NOT_FOUND');
  });

  it('refuses a malformed AGENT_COMMAND frame without acting on the page', async () => {
    startRuntime();
    const socket = await openSocket();
    afterGeneration();

    socket.deliver({
      protocol_version: '1.0',
      type: 'AGENT_COMMAND',
      command: 'keep_working',
    });

    expect(socket.framesOfType('AGENT_COMMAND_RESULT')).toHaveLength(0);
    expect(document.getElementById('create-pr-btn')!.hidden).toBe(true);
  });

  it('stops the generation through the page and reports the request once', async () => {
    startRuntime();
    const socket = await openSocket();

    socket.deliver({
      protocol_version: '1.0',
      type: 'SEND_MESSAGE',
      request_id: 'req_stop',
      idempotency_key: 'idem_stop',
      prompt: 'a long generation',
    });
    await flush(1);

    socket.deliver({
      protocol_version: '1.0',
      type: 'AGENT_COMMAND',
      command_id: 'cmd_3',
      command: 'stop',
    });
    await flush(2);

    const results = socket.framesOfType('AGENT_COMMAND_RESULT');
    expect(results).toHaveLength(1);
    expect(results[0].ok).toBe(true);

    const responses = socket.framesOfType('RESPONSE');
    expect(responses).toHaveLength(1);
    expect((responses[0].response as Record<string, unknown>).status).toBe('cancelled');
    expect((responses[0].response as Record<string, unknown>).request_id).toBe('req_stop');
    // The provider's own stop control was used, so the page stopped generating.
    expect(document.getElementById('generating-spinner')!.hidden).toBe(true);
  });

  it('reports a verification wall as VERIFICATION_REQUIRED, not as a plain failure', async () => {
    startRuntime();
    const socket = await openSocket();
    document.getElementById('manual-verification-wall')!.hidden = false;

    socket.deliver({
      protocol_version: '1.0',
      type: 'AGENT_COMMAND',
      command_id: 'cmd_4',
      command: 'keep_working',
    });

    expect(socket.framesOfType('VERIFICATION_REQUIRED')).toHaveLength(1);
    const results = socket.framesOfType('AGENT_COMMAND_RESULT');
    expect(results[0].ok).toBe(false);
    expect((results[0].error as Record<string, string>).code).toBe('USER_ACTION_REQUIRED');
  });
});

describe('AGENT_COMMAND frame validation', () => {
  it('accepts a well-formed command frame', () => {
    const frame = validateInboundFrame({
      protocol_version: '1.0',
      type: 'AGENT_COMMAND',
      command_id: 'cmd_1',
      command: 'select_repo',
      arguments: { repo: 'oldman-088/multi-agent-project' },
    });
    expect(frame).toMatchObject({
      type: 'AGENT_COMMAND',
      command_id: 'cmd_1',
      command: 'select_repo',
      arguments: { repo: 'oldman-088/multi-agent-project' },
    });
  });

  it('rejects a frame without a command id', () => {
    expect(() =>
      validateInboundFrame({ type: 'AGENT_COMMAND', command: 'keep_working' }),
    ).toThrow(/command_id/);
  });

  it('rejects a frame without a command', () => {
    expect(() =>
      validateInboundFrame({ type: 'AGENT_COMMAND', command_id: 'cmd_1' }),
    ).toThrow(/command/);
  });

  it('rejects arguments that are not a flat object of strings', () => {
    expect(() =>
      validateInboundFrame({
        type: 'AGENT_COMMAND',
        command_id: 'cmd_1',
        command: 'keep_working',
        arguments: ['not', 'an', 'object'],
      }),
    ).toThrow(/arguments/);
    expect(() =>
      validateInboundFrame({
        type: 'AGENT_COMMAND',
        command_id: 'cmd_1',
        command: 'keep_working',
        arguments: { repo: { nested: true } },
      }),
    ).toThrow(/must be a string/);
  });

  it('rejects an argument name that is not an identifier', () => {
    expect(() =>
      validateInboundFrame({
        type: 'AGENT_COMMAND',
        command_id: 'cmd_1',
        command: 'keep_working',
        arguments: { 'repo name': 'x' },
      }),
    ).toThrow(/argument name/);
  });

  it('bounds an oversized prompt instead of rejecting the frame', () => {
    const frame = validateInboundFrame({
      type: 'AGENT_COMMAND',
      command_id: 'cmd_1',
      command: 'submit',
      arguments: { prompt: 'x'.repeat(200_000) },
    }) as unknown as { arguments: { prompt: string } };
    expect(frame.arguments.prompt.length).toBe(120_000);
  });

  it('bounds the known arguments with the protocol’s own limits', () => {
    const frame = validateInboundFrame({
      type: 'AGENT_COMMAND',
      command_id: 'cmd_1',
      command: 'submit',
      arguments: {
        request_id: 'r'.repeat(500),
        idempotency_key: 'k'.repeat(500),
        repo: 'o'.repeat(1_000),
      },
    }) as unknown as { arguments: Record<string, string> };
    expect(frame.arguments.request_id).toHaveLength(128);
    expect(frame.arguments.idempotency_key).toHaveLength(256);
    expect(frame.arguments.repo).toHaveLength(400);
  });
});
