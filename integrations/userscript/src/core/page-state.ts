// Page-state reporter (SPEC §6 Phase 1.4 / docs/PROTOCOL.md §4).
//
// Two vocabularies are reported side by side, exactly as the bridge stores them:
//   - `BridgeSessionState` — the connection/queue state the bridge owns;
//   - `AgentPageState` — what the page itself is doing (generating, PR ready, …).
//
// The page reporter is the only module that reads DOM state outside a request, and
// it reads through the adapter selectors. A failed selector is never an exception
// here: a report that cannot determine a state simply omits it.

import type { ProviderAdapter } from './adapter';
import { isPresent } from './dom';

export type AgentPageState =
  | 'ready'
  | 'generating'
  | 'idle'
  | 'keep_working_visible'
  | 'tool_call_limit'
  | 'pr_ready'
  | 'needs_human'
  | 'offline';

export interface PageStateReport {
  state: AgentPageState;
  generating: boolean;
  keepWorkingVisible: boolean;
  prButtonVisible: boolean;
  /** Selectors from `stop_selectors` that are present right now. */
  stopSelectorsPresent: string[];
  /** Adapter failure-state rules that matched, with their typed error code. */
  failures: { selector: string; error: string; pageState?: string }[];
  url: string;
  title: string;
  ts: number;
}

export interface PageStateReporterOptions {
  /** Resolved on every read, so an adapter pushed by the bridge applies live. */
  getAdapter: () => ProviderAdapter;
  root?: ParentNode;
  location?: Pick<Location, 'href' | 'origin'>;
  title?: () => string;
  now?: () => number;
}

export class PageStateReporter {
  private readonly options: PageStateReporterOptions;
  private readonly root: ParentNode;
  private readonly locationRef: Pick<Location, 'href' | 'origin'>;
  private readonly titleOf: () => string;
  private readonly now: () => number;
  private bridgeStatus: string = 'READY';

  constructor(options: PageStateReporterOptions) {
    this.options = options;
    this.root = options.root ?? document;
    this.locationRef = options.location ?? window.location;
    this.titleOf = options.title ?? (() => document.title);
    this.now = options.now ?? Date.now;
  }

  private get adapter(): ProviderAdapter {
    return this.options.getAdapter();
  }

  /**
   * The reporter reads the adapter through `getAdapter()` on every call, so this is
   * only a notification hook for callers that want to record the swap.
   */
  setAdapter(_adapter: ProviderAdapter): void {
    this.lastAdapterProvider = _adapter.provider;
  }

  lastAdapterProvider: string | null = null;

  /** Keep the last supervisor status so `bridgeState()` can report it. */
  setBridgeStatus(status: string): void {
    this.bridgeStatus = status;
  }

  get lastBridgeStatus(): string {
    return this.bridgeStatus;
  }

  report(): PageStateReport {
    const present = (selector: string | undefined): boolean => isPresent(selector, this.root);

    const generating = present(this.adapter.selectors.generating_indicator);
    const keepWorkingVisible = present(this.adapter.selectors.keep_working_button);
    const prButtonVisible = present(this.adapter.selectors.pr_button);
    const stopSelectorsPresent = this.adapter.stop_selectors.filter((selector) => present(selector));
    const failures = (this.adapter.capabilities.failure_states ?? []).filter((rule) =>
      present(rule.selector),
    );

    let state: AgentPageState = 'ready';
    if (generating) state = 'generating';
    else if (failures.length > 0) {
      const first = failures[0];
      state = (first.pageState as AgentPageState | undefined) ?? 'needs_human';
    } else if (stopSelectorsPresent.length > 0) state = 'needs_human';
    else if (prButtonVisible && keepWorkingVisible) state = 'pr_ready';
    else if (keepWorkingVisible) state = 'keep_working_visible';

    return {
      state,
      generating,
      keepWorkingVisible,
      prButtonVisible,
      stopSelectorsPresent,
      failures,
      url: this.locationRef.href,
      title: this.titleOf().slice(0, 200),
      ts: this.now(),
    };
  }

  /** The value sent in the first HEARTBEAT (`READY` or `WAITING_FOR_USER`). */
  bridgeState(): 'READY' | 'WAITING_FOR_USER' | 'BUSY' | 'DISCONNECTED' {
    if (this.bridgeStatus === 'fatal' || this.bridgeStatus === 'stopped') return 'DISCONNECTED';
    const report = this.report();
    if (report.generating) return 'BUSY';
    if (report.state === 'needs_human' || report.state === 'tool_call_limit') return 'WAITING_FOR_USER';
    return 'READY';
  }
}
