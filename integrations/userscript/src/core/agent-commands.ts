// Agent-mode commands — the page side of the agent-mode protocol
// (SPEC §6 Phase 1.3 "agent-mode commands work", §4.4, §6 Phase 1.4).
//
// The bridge drives a provider tab through the commands below. Every command acts
// through the adapter's declared selectors and through the page's *visible* UI — the
// script never reaches into provider internals, never reads cookies, and never
// touches a verification, login, or terms wall.
//
// The command names mirror `AgentCommandName` in
// `integrations/browser_bridge/protocol.py`, so a command the bridge knows is a
// command this script can execute. The read-only/stop split mirrors
// `READ_ONLY_OR_STOP_COMMANDS` in the same module: those three commands stay
// available while the tab is `WAITING_FOR_USER`, and every other command is
// refused with `USER_ACTION_REQUIRED` so the owner keeps control.

import { NexusError } from './errors';
import { queryActive } from './dom';
import type { ProviderAdapter, SelectorName } from './adapter';
import type { AgentPageState, PageStateReporter } from './page-state';
import type { RequestManager } from './request-manager';
import { bounded, MAX_RESPONSE_CHARS } from '../security/schema';

/** Every agent-mode command this script can execute. */
export const AGENT_COMMANDS = [
  'new_session',
  'submit',
  'keep_working',
  'stop',
  'read_last_reply',
  'selector_test',
  'select_repo',
  'create_pr',
  'close_feedback',
] as const;

export type AgentCommandName = (typeof AGENT_COMMANDS)[number];

const AGENT_COMMAND_SET = new Set<string>(AGENT_COMMANDS);

export function isAgentCommandName(value: unknown): value is AgentCommandName {
  return typeof value === 'string' && AGENT_COMMAND_SET.has(value);
}

/** Commands that only read the page; the bridge may run them while waiting for a human. */
export const READ_ONLY_AGENT_COMMANDS = ['read_last_reply', 'selector_test'] as const;

/** Commands the bridge allows while the tab is `WAITING_FOR_USER` (SPEC §6 Phase 1.4). */
export const READ_ONLY_OR_STOP_AGENT_COMMANDS: readonly AgentCommandName[] = [
  ...READ_ONLY_AGENT_COMMANDS,
  'stop',
];

/**
 * The commands that need the provider's agent-mode UI.
 *
 * They are the ones backed by the optional selectors `keep_working_button`,
 * `repository_selector` and `pr_button`, so an adapter that declares
 * `capabilities.agent_mode: unsupported` cannot serve them.
 */
export const AGENT_MODE_COMMANDS: readonly AgentCommandName[] = [
  'keep_working',
  'select_repo',
  'create_pr',
];

/** A pull-request URL as the page publishes it. */
const PR_URL_PATTERN = /https?:\/\/(?:www\.)?github\.com\/[^\s"'<>]+\/pull\/\d+/i;

/** How far up the DOM the PR-URL lookup walks before giving up. */
const PR_URL_ANCESTOR_DEPTH = 6;

/** Every selector name an adapter may declare, required ones first. */
const ALL_SELECTOR_NAMES: readonly SelectorName[] = [
  'input',
  'send',
  'stop',
  'reply_container',
  'generating_indicator',
  'keep_working_button',
  'pr_button',
  'repository_selector',
];

export type AgentCommandArguments = Record<string, string>;

export interface AgentCommandOutcome {
  ok: boolean;
  command: string;
  /** The page state after the command ran (`AgentPageState`). */
  state: AgentPageState;
  /** Command-specific, already-bounded result data. */
  data: Record<string, unknown>;
  /** `null` on success; otherwise the typed error code and a redacted detail. */
  error: { code: string; message: string } | null;
}

export interface AgentCommandExecutorOptions {
  /** Resolved on every use, so an adapter pushed by the bridge applies live. */
  getAdapter: () => ProviderAdapter;
  requests: RequestManager;
  pageState: PageStateReporter;
  root?: ParentNode;
}

export class AgentCommandExecutor {
  private readonly options: AgentCommandExecutorOptions;
  private readonly root: ParentNode;

  constructor(options: AgentCommandExecutorOptions) {
    this.options = options;
    this.root = options.root ?? document;
  }

  private get adapter(): ProviderAdapter {
    return this.options.getAdapter();
  }

  private get requests(): RequestManager {
    return this.options.requests;
  }

  private get pageState(): PageStateReporter {
    return this.options.pageState;
  }

  /**
   * Run a command and never throw.
   *
   * The bridge always gets an answer: a typed error code and the current page
   * state, so a failed command is visibly different from a command that was never
   * delivered.
   */
  execute(
    command: string,
    args: AgentCommandArguments = {},
    commandId = '',
  ): AgentCommandOutcome {
    try {
      return this.run(command, args, commandId);
    } catch (error) {
      const typed =
        error instanceof NexusError
          ? error
          : new NexusError('SEND_FAILED', {
              detail: error instanceof Error ? error.message : String(error),
              cause: error,
            });
      return {
        ok: false,
        command,
        state: this.currentState(),
        data: {},
        error: { code: typed.code, message: bounded(typed.detail || typed.code, 200) },
      };
    }
  }

  /** Run a command, throwing a typed error when it cannot be completed. */
  run(command: string, args: AgentCommandArguments = {}, commandId = ''): AgentCommandOutcome {
    if (!isAgentCommandName(command)) {
      throw new NexusError('SEND_FAILED', {
        detail: `unsupported agent command "${bounded(command, 40)}"`,
      });
    }
    const data = this.dispatch(command, args, commandId);
    return {
      ok: true,
      command,
      state: this.currentState(),
      data,
      error: null,
    };
  }

  /**
   * Refuse an agent-mode command when the adapter says the provider has no
   * agent-mode UI.
   *
   * `capabilities.agent_mode` is part of the adapter contract — the `mock` adapter
   * declares `supported`, the `generic` one `unsupported` — so the script honours
   * it instead of reporting a confusing "selector missing" error for a control
   * the provider was never going to have.
   */
  private assertAgentModeSupported(command: AgentCommandName): void {
    if (!(AGENT_MODE_COMMANDS as readonly string[]).includes(command)) return;
    const capability = this.adapter.capabilities.agent_mode;
    if (capability === 'supported') return;
    throw new NexusError('UNSUPPORTED_COMMAND', {
      detail: `the ${this.adapter.provider} adapter does not support agent mode (${capability})`,
    });
  }

  private dispatch(
    command: AgentCommandName,
    args: AgentCommandArguments,
    commandId: string,
  ): Record<string, unknown> {
    this.assertAgentModeSupported(command);
    switch (command) {
      case 'new_session':
        return this.newSession();
      case 'submit':
        return this.submit(args, commandId);
      case 'keep_working':
        return this.keepWorking();
      case 'stop':
        return this.stop();
      case 'read_last_reply':
        return this.readLastReply();
      case 'selector_test':
        return this.selectorTest();
      case 'select_repo':
        return this.selectRepo(args);
      case 'create_pr':
        return this.createPr();
      case 'close_feedback':
        return this.closeFeedback();
      default:
        throw new NexusError('SEND_FAILED', { detail: `unsupported agent command "${command}"` });
    }
  }

  private currentState(): AgentPageState {
    return this.pageState.report().state;
  }

  /**
   * Refuse to act while the page shows a verification, login, or terms wall.
   *
   * Read-only commands skip this check: the bridge is allowed to inspect the page
   * while it waits for the owner (SPEC §6 Phase 1.4).
   */
  private assertNoHumanWall(command: AgentCommandName): void {
    if ((READ_ONLY_OR_STOP_AGENT_COMMANDS as readonly string[]).includes(command)) return;
    const failure = this.requests.detectFailureState();
    if (failure) throw failure;
  }

  /** Resolve an adapter selector, or throw `SELECTOR_NOT_FOUND` naming the selector. */
  private require(selectorName: SelectorName): HTMLElement {
    const selector = this.adapter.selectors[selectorName];
    if (!selector) {
      throw new NexusError('SELECTOR_NOT_FOUND', {
        detail: `the ${this.adapter.provider} adapter declares no "${selectorName}" selector`,
        selector: selectorName,
      });
    }
    const element = queryActive<HTMLElement>(selector, this.root);
    if (!element) {
      throw new NexusError('SELECTOR_NOT_FOUND', {
        detail: `the "${selectorName}" control is not available on the page`,
        selector: selectorName,
      });
    }
    return element;
  }

  /** Start a fresh provider session by clearing the last reply. */
  private newSession(): Record<string, unknown> {
    this.assertNoHumanWall('new_session');
    const container = this.require('reply_container');
    container.textContent = '';
    return { cleared: true };
  }

  /** Submit a prompt through the visible UI, reusing the request manager's rules. */
  private submit(args: AgentCommandArguments, commandId: string): Record<string, unknown> {
    this.assertNoHumanWall('submit');
    const prompt = args.prompt ?? '';
    if (prompt.trim() === '') {
      throw new NexusError('SEND_FAILED', { detail: 'submit needs a prompt' });
    }
    const requestId = args.request_id ?? `cmd_${bounded(commandId || 'submit', 100)}`;
    const idempotencyKey = args.idempotency_key ?? `idem_${bounded(commandId || requestId, 100)}`;
    this.requests.handleSendMessage({ requestId, idempotencyKey, prompt });
    return { request_id: requestId, idempotency_key: idempotencyKey };
  }

  /** Ask the provider to keep working: the agent-mode "keep working" control. */
  private keepWorking(): Record<string, unknown> {
    this.assertNoHumanWall('keep_working');
    const button = this.require('keep_working_button');
    this.click(button, 'keep_working_button');
    return { clicked: true };
  }

  /** Stop the generation through the provider's own stop control. */
  private stop(): Record<string, unknown> {
    const response = this.requests.stopActive();
    return { stopped: true, request_id: response?.request_id ?? null };
  }

  /** Read the last reply the provider produced. */
  private readLastReply(): Record<string, unknown> {
    const container = this.require('reply_container');
    return { reply: bounded(container.textContent ?? '', MAX_RESPONSE_CHARS) };
  }

  /**
   * Report which adapter selectors still resolve — the Connection Manager's
   * "selector test" step (SPEC §6 Phase 1.7).
   *
   * `found` is presence in the DOM and `active` is visibility: a provider keeps
   * its spinner and banners in the DOM and hides them until they are needed.
   */
  private selectorTest(): Record<string, unknown> {
    const selectors: Record<string, { found: boolean; active: boolean }> = {};
    let ok = true;
    for (const name of ALL_SELECTOR_NAMES) {
      const selector = this.adapter.selectors[name];
      if (!selector) {
        selectors[name] = { found: false, active: false };
        continue;
      }
      const found = this.root.querySelector(selector) !== null;
      const active = queryActive(selector, this.root) !== null;
      selectors[name] = { found, active };
      if (!found) ok = false;
    }
    return { ok, selectors };
  }

  /** Choose the repository the provider will work on. */
  private selectRepo(args: AgentCommandArguments): Record<string, unknown> {
    this.assertNoHumanWall('select_repo');
    const repo = (args.repo ?? '').trim();
    if (repo === '') {
      throw new NexusError('SEND_FAILED', { detail: 'select_repo needs a repository name' });
    }
    const select = this.require('repository_selector');
    if (!(select instanceof HTMLSelectElement)) {
      throw new NexusError('SELECTOR_NOT_FOUND', {
        detail: 'the repository selector is not a select element',
        selector: 'repository_selector',
      });
    }
    select.value = repo;
    if (select.value !== repo) {
      throw new NexusError('SEND_FAILED', {
        detail: 'the page does not offer the requested repository',
      });
    }
    // The page listens for `change`; without it the provider never sees the choice.
    select.dispatchEvent(new Event('change', { bubbles: true }));
    return { repo };
  }

  /** Create the pull request through the provider's own PR control. */
  private createPr(): Record<string, unknown> {
    this.assertNoHumanWall('create_pr');
    const button = this.require('pr_button');
    this.click(button, 'pr_button');
    return { clicked: true, pr_url: this.readPrUrl(button) };
  }

  /**
   * Find the pull-request URL the page published after the PR control was used.
   *
   * The adapter has no selector for the output element, so the URL is looked up in
   * the subtree of the PR control's nearest ancestors — the same region the page
   * renders the result in. Nothing outside that region is read.
   */
  private readPrUrl(button: HTMLElement): string | null {
    let node: Element | null = button.parentElement;
    for (let depth = 0; node && depth < PR_URL_ANCESTOR_DEPTH; depth += 1) {
      const match = PR_URL_PATTERN.exec(node.textContent ?? '');
      if (match) return bounded(match[0], 400);
      node = node.parentElement;
    }
    return null;
  }

  /**
   * Close the feedback loop: stop waiting for more output and report the state.
   *
   * Nothing destructive is written — the last reply stays readable, exactly as the
   * bridge's own `close_feedback` behaves.
   */
  private closeFeedback(): Record<string, unknown> {
    const response = this.requests.stopActive();
    return { closed: true, request_id: response?.request_id ?? null };
  }

  private click(element: HTMLElement, selectorName: SelectorName): void {
    try {
      element.click();
    } catch (cause) {
      throw new NexusError('SEND_FAILED', {
        detail: `the "${selectorName}" control threw when clicked`,
        selector: selectorName,
        cause,
      });
    }
  }
}
