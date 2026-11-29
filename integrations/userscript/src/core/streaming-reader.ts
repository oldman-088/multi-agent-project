// Streaming reader (SPEC §6 Phase 1.3).
//
// Watches the adapter's `reply_container` with a MutationObserver and emits a text
// delta on every change while the provider is generating, so the bridge can forward
// partial output instead of waiting for the whole answer. It also owns the two
// completion rules the spec fixes:
//
//   - the generating indicator has disappeared AND
//   - the response text has been stable for `completion.stable_ms`,
//   - with a hard `completion.timeout_ms` ceiling that raises `GENERATION_TIMEOUT`.
//
// Deltas are diff-based (common prefix/suffix), not full snapshots, so a provider
// that re-renders the whole container on every token still produces sane deltas.

import { NexusError } from './errors';
import { isPresent, queryActive } from './dom';
import type { CompletionRules, ProviderAdapter } from './adapter';

export interface StreamingReaderOptions {
  adapter: ProviderAdapter;
  root?: ParentNode;
  /** Called for each text delta, in order. */
  onDelta: (delta: string, fullText: string) => void;
  /** Called once, when the completion rules fire. */
  onComplete: (fullText: string) => void;
  onError: (error: NexusError) => void;
  /** Injecting a constructor keeps the reader testable outside a browser. */
  MutationObserverImpl?: typeof MutationObserver;
  /** Injecting timers keeps the tests deterministic. */
  setIntervalImpl?: typeof setInterval;
  clearIntervalImpl?: typeof clearInterval;
  /** Poll interval for the stability check; defaults to a quarter of stable_ms. */
  pollMs?: number;
  /** Clock, injected so the stability rules are testable without real time. */
  now?: () => number;
}

export interface StreamStats {
  deltas: number;
  characters: number;
  startedAt: number;
  /** Set only when the completion rules fired; a timeout leaves it null. */
  completedAt: number | null;
  /** Set whenever the reader stopped for any reason (completion or timeout). */
  endedAt: number | null;
}

/** Longest common prefix length of two strings. */
export function commonPrefixLength(a: string, b: string): number {
  const limit = Math.min(a.length, b.length);
  let index = 0;
  while (index < limit && a.charCodeAt(index) === b.charCodeAt(index)) index += 1;
  return index;
}

/** Longest common suffix length of two strings, bounded so deltas stay readable. */
export function commonSuffixLength(a: string, b: string, maxSuffix = 256): number {
  const limit = Math.min(a.length, b.length, maxSuffix);
  let index = 0;
  while (index < limit && a.charCodeAt(a.length - 1 - index) === b.charCodeAt(b.length - 1 - index)) {
    index += 1;
  }
  return index;
}

/**
 * The delta between two snapshots of a streamed answer.
 *
 * Providers append (fast path: pure suffix), but some re-render and rewrite an
 * earlier word. In that case the delta is the changed middle span, which is what a
 * consumer needs in order to patch its own copy.
 */
export function diffStreamText(previous: string, next: string): { delta: string; kind: 'append' | 'rewrite' | 'none' } {
  if (next === previous) return { delta: '', kind: 'none' };
  if (next.startsWith(previous)) return { delta: next.slice(previous.length), kind: 'append' };
  const prefix = commonPrefixLength(previous, next);
  const suffix = commonSuffixLength(previous.slice(prefix), next.slice(prefix));
  const end = next.length - suffix;
  return { delta: next.slice(prefix, Math.max(prefix, end)), kind: 'rewrite' };
}

export class StreamingReader {
  private readonly options: StreamingReaderOptions;
  private readonly adapter: ProviderAdapter;
  private readonly rules: CompletionRules;
  private readonly root: ParentNode;
  private observer: MutationObserver | null = null;
  private timer: ReturnType<typeof setInterval> | null = null;
  private fullText = '';
  private lastChangeAt = 0;
  private completed = false;
  private timedOut = false;
  private startedAt = 0;
  private endedAt: number | null = null;
  private deltaCount = 0;
  private readonly now: () => number;

  constructor(options: StreamingReaderOptions) {
    this.options = options;
    this.adapter = options.adapter;
    this.rules = options.adapter.completion;
    this.root = options.root ?? document;
    this.now = options.now ?? Date.now;
  }

  get stats(): StreamStats {
    return {
      deltas: this.deltaCount,
      characters: this.fullText.length,
      startedAt: this.startedAt,
      completedAt: this.endedAt !== null && this.completed && this.timedOut === false ? this.endedAt : null,
      endedAt: this.endedAt,
    };
  }

  get text(): string {
    return this.fullText;
  }

  /** Begin observing. Idempotent: a second call is ignored. */
  start(): void {
    if (this.observer !== null) return;
    this.startedAt = this.now();
    this.lastChangeAt = this.startedAt;
    this.completed = false;
    this.timedOut = false;
    this.endedAt = null;

    const Observer = this.options.MutationObserverImpl ?? MutationObserver;
    const container = queryActive(this.adapter.selectors.reply_container, this.root);
    this.observer = new Observer(() => this.pump());
    this.observer.observe(container ?? this.root, {
      childList: true,
      characterData: true,
      subtree: true,
    });

    const poll = this.options.pollMs ?? Math.max(20, Math.round(this.rules.stable_ms / 4));
    const setIntervalFn = this.options.setIntervalImpl ?? setInterval;
    this.timer = setIntervalFn(() => this.checkCompletion(), poll);
    // Give the bridge the first chunk even when the container already had text.
    this.pump();
  }

  stop(): void {
    this.observer?.disconnect();
    this.observer = null;
    if (this.timer !== null) {
      const clearFn = this.options.clearIntervalImpl ?? clearInterval;
      clearFn(this.timer);
      this.timer = null;
    }
  }

  /** Read the container and emit a delta when it changed. */
  pump(): void {
    if (this.completed) return;
    const container = queryActive(this.adapter.selectors.reply_container, this.root);
    const nextText = container?.textContent ?? '';
    if (nextText === this.fullText) return;

    const { delta, kind } = diffStreamText(this.fullText, nextText);
    this.fullText = nextText;
    if (delta.length > 0 && kind !== 'none') {
      this.deltaCount += 1;
      this.lastChangeAt = this.now();
      this.options.onDelta(delta, this.fullText);
    }
  }

  /**
   * Apply the completion rules. Exposed so the request manager can force a check
   * (for example after a `stop` command) without waiting for the next poll.
   */
  checkCompletion(now = this.now()): void {
    if (this.completed) return;

    const elapsed = now - this.startedAt;
    if (elapsed > this.rules.timeout_ms) {
      this.completed = true;
      this.timedOut = true;
      this.endedAt = now;
      this.stop();
      this.options.onError(
        new NexusError('GENERATION_TIMEOUT', {
          detail: `no completion within ${this.rules.timeout_ms}ms`,
        }),
      );
      return;
    }

    const generating = isPresent(this.adapter.selectors.generating_indicator, this.root);
    const stableFor = now - this.lastChangeAt;
    if (!generating && stableFor >= this.rules.stable_ms && this.fullText.trim() !== '') {
      this.completed = true;
      this.endedAt = now;
      this.stop();
      this.options.onComplete(this.fullText);
    }
  }

  /** The generating indicator is visible right now. */
  isGenerating(): boolean {
    return isPresent(this.adapter.selectors.generating_indicator, this.root);
  }
}
