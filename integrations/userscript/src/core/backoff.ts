// Exponential backoff with full jitter (SPEC §6 Phase 1.3 "reconnection with
// exponential backoff").
//
// Full jitter (`random(0, capped)`) rather than a fixed delay matters here: every
// employee profile may run this script at once, and a bridge restart must not
// produce a thundering herd on the same millisecond.

export interface BackoffOptions {
  baseMs?: number;
  maxMs?: number;
  factor?: number;
  /** Deterministic random source, injected by tests. */
  random?: () => number;
}

export class ExponentialBackoff {
  private readonly baseMs: number;
  private readonly maxMs: number;
  private readonly factor: number;
  private readonly random: () => number;
  private attempt = 0;

  constructor(options: BackoffOptions = {}) {
    this.baseMs = options.baseMs ?? 500;
    this.maxMs = options.maxMs ?? 30_000;
    this.factor = options.factor ?? 2;
    this.random = options.random ?? Math.random;
  }

  get attempts(): number {
    return this.attempt;
  }

  /** The deterministic ceiling for the current attempt (before jitter). */
  ceiling(): number {
    const raw = this.baseMs * this.factor ** this.attempt;
    return Math.min(this.maxMs, Math.round(raw));
  }

  /** Advance the attempt counter and return the next delay, jittered. */
  next(): number {
    const ceiling = this.ceiling();
    this.attempt += 1;
    return Math.round(this.random() * ceiling);
  }

  /** The human-visible message for a given attempt number, used by the UI tip. */
  describe(attempt = this.attempt): string {
    const raw = this.baseMs * this.factor ** attempt;
    const seconds = Math.min(this.maxMs, raw) / 1000;
    return `Reconnecting in up to ${seconds.toFixed(1)}s (attempt ${attempt + 1})`;
  }

  reset(): void {
    this.attempt = 0;
  }
}

/** A cancellable sleep, so a close during the wait does not leak a timer. */
export function abortableDelay(
  ms: number,
  signal?: AbortSignal,
): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new Error('aborted'));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    function onAbort(): void {
      clearTimeout(timer);
      reject(new Error('aborted'));
    }
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}
