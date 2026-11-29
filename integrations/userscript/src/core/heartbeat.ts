// Heartbeat supervisor (SPEC §6 Phase 1.3 "heartbeat").
//
// The bridge answers every HEARTBEAT with HEARTBEAT_ACK and, on the first one,
// issues the short-lived session token that the rest of the connection uses. This
// class owns the timer and the liveness judgement: a socket that has not produced an
// ACK within `timeoutMs` is stale, and the connection manager should reconnect even
// though the browser still thinks the socket is open (a common failure when the
// laptop sleeps).

export interface HeartbeatOptions {
  intervalMs?: number;
  timeoutMs?: number;
  onBeat: () => void;
  onTimeout: () => void;
  now?: () => number;
}

export class Heartbeat {
  readonly intervalMs: number;
  readonly timeoutMs: number;
  private readonly onBeat: () => void;
  private readonly onTimeout: () => void;
  private readonly now: () => number;
  private timer: ReturnType<typeof setInterval> | null = null;
  private lastAckAt: number | null = null;
  private beatsSent = 0;

  constructor(options: HeartbeatOptions) {
    this.intervalMs = options.intervalMs ?? 15_000;
    this.timeoutMs = options.timeoutMs ?? 45_000;
    this.onBeat = options.onBeat;
    this.onTimeout = options.onTimeout;
    this.now = options.now ?? Date.now;
  }

  get isRunning(): boolean {
    return this.timer !== null;
  }

  get sent(): number {
    return this.beatsSent;
  }

  start(): void {
    if (this.timer !== null) return;
    this.lastAckAt = this.now();
    this.timer = setInterval(() => this.tick(), this.intervalMs);
  }

  stop(): void {
    if (this.timer !== null) {
      clearInterval(this.timer);
      this.timer = null;
    }
  }

  /** Called by the message handler for every HEARTBEAT_ACK. */
  acknowledge(sessionToken?: string): void {
    this.lastAckAt = this.now();
    void sessionToken;
  }

  /** Milliseconds since the last ACK, or null before the first one. */
  staleness(): number | null {
    if (this.lastAckAt === null) return null;
    return this.now() - this.lastAckAt;
  }

  /** One interval tick: send a beat and declare the socket stale when overdue. */
  tick(): void {
    const stale = this.staleness();
    if (stale !== null && stale > this.timeoutMs) {
      this.stop();
      this.onTimeout();
      return;
    }
    this.beatsSent += 1;
    this.onBeat();
  }
}
