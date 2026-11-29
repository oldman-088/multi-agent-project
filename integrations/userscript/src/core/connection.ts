// Connection supervisor: bridge client + heartbeat + exponential backoff.
//
// This is the only module that decides *when* to reconnect. The rule set is fixed:
//   - a fatal close code (revoked, bad credential, wrong origin, old script) stops
//     reconnecting until the human acts — retrying would just spin;
//   - anything else backs off with full jitter, resetting on a successful open;
//   - a request that was in flight when the socket died is reported as
//     `UNCERTAIN_SUBMISSION` and is never resent.

import { ExponentialBackoff, abortableDelay, type BackoffOptions } from './backoff';
import { BridgeClient, FATAL_CLOSE_REASONS } from './bridge-client';
import type { BridgeCloseReason } from './bridge-client';
import { Heartbeat, type HeartbeatOptions } from './heartbeat';
import type { Logger } from './logger';
import type { MessageHandler } from './message-handler';
import type { InboundFrame } from '../security/schema';
import type { NormalizedResponse } from './normalizer';
import type { RequestManager } from './request-manager';

export type ConnectionStatus =
  | 'idle'
  | 'connecting'
  | 'open'
  | 'reconnecting'
  | 'stopped'
  | 'fatal';

export interface ConnectionSupervisorOptions {
  client: BridgeClient;
  handler: MessageHandler;
  requests: RequestManager;
  logger?: Logger;
  onStatus?: (status: ConnectionStatus, detail?: string) => void;
  backoff?: BackoffOptions;
  heartbeat?: Partial<Omit<HeartbeatOptions, 'onBeat' | 'onTimeout'>>;
  /** Injected by tests so reconnection can be awaited without real timers. */
  delay?: (ms: number) => Promise<void>;
  maxReconnectAttempts?: number;
  /** Called after every successful open (used to re-request the adapter). */
  onOpen?: () => void;
}

export class ConnectionSupervisor {
  private readonly options: ConnectionSupervisorOptions;
  private readonly client: BridgeClient;
  private readonly backoff: ExponentialBackoff;
  private readonly heartbeat: Heartbeat;
  private status: ConnectionStatus = 'idle';
  private lastReason: BridgeCloseReason | null = null;
  private connecting = false;
  private stopped = false;
  private reconnecting = false;

  constructor(options: ConnectionSupervisorOptions) {
    this.options = options;
    this.client = options.client;
    this.backoff = new ExponentialBackoff(options.backoff);
    this.heartbeat = new Heartbeat({
      ...options.heartbeat,
      onBeat: () => {
        const state = this.options.handler.publishPageState().state;
        this.options.handler.sendHeartbeat(state === 'generating' ? 'BUSY' : 'READY');
      },
      onTimeout: () => {
        this.options.logger?.warn('bridge.heartbeat_timeout', {});
        this.client.close(4000, 'heartbeat timeout');
      },
    });

    this.client.setHandlers({
      onOpen: () => this.onOpen(),
      onFrame: (frame) => this.onFrame(frame),
      onClose: (reason) => this.onClose(reason),
    });
  }

  get currentStatus(): ConnectionStatus {
    return this.status;
  }

  get closeReason(): BridgeCloseReason | null {
    return this.lastReason;
  }

  get attempts(): number {
    return this.backoff.attempts;
  }

  private setStatus(status: ConnectionStatus, detail?: string): void {
    this.status = status;
    this.options.onStatus?.(status, detail);
  }

  start(): void {
    if (this.connecting || this.status === 'open' || this.status === 'reconnecting') return;
    this.stopped = false;
    this.connecting = true;
    this.setStatus('connecting');
    try {
      this.client.connect();
    } catch (error) {
      this.connecting = false;
      this.options.logger?.error('bridge.connect_failed', {
        detail: error instanceof Error ? error.message : String(error),
      });
      this.setStatus('fatal', error instanceof Error ? error.message : String(error));
    }
  }

  stop(): void {
    this.stopped = true;
    this.heartbeat.stop();
    this.client.close(1000, 'supervisor stopped');
    this.setStatus('stopped');
  }

  /**
   * A tab restored from the back/forward cache lost its socket while the document was
   * frozen. Discard whatever socket survived and open a fresh one, without stacking a
   * second connection on top of a live one.
   */
  restore(): void {
    this.heartbeat.stop();
    this.client.close(1000, 'page restored from bfcache');
    this.stopped = false;
    this.connecting = false;
    this.reconnecting = false;
    this.backoff.reset();
    this.start();
  }

  /** Forget the previous fatal reason (after the human re-pairs) and retry now. */
  restart(): void {
    this.stopped = false;
    this.backoff.reset();
    this.lastReason = null;
    this.start();
  }

  private onOpen(): void {
    this.connecting = false;
    this.reconnecting = false;
    this.backoff.reset();
    this.setStatus('open');
    this.heartbeat.start();
    // Re-announce the page and ask for the live adapter on every (re)open, so a
    // bridge restart does not leave it with a stale page state or a stale adapter.
    this.options.handler.publishPageState();
    this.options.onOpen?.();
  }

  private onFrame(frame: InboundFrame): void {
    if (frame.type === 'HEARTBEAT_ACK') this.heartbeat.acknowledge(frame.session_token);
    this.options.handler.handle(frame);
  }

  private onClose(reason: BridgeCloseReason): void {
    this.lastReason = reason;
    this.reconnecting = false;
    this.heartbeat.stop();
    this.connecting = false;

    // Anything mid-flight across a socket death is uncertain, never retried. The
    // request manager's response sink already puts it on the wire, so nothing is
    // sent from here — reporting it twice would look like two failed submissions.
    this.uncertainInFlight();

    if (FATAL_CLOSE_REASONS.includes(reason)) {
      this.options.logger?.error('bridge.closed_fatal', { reason });
      this.setStatus('fatal', reason);
      return;
    }
    if (this.stopped) {
      this.setStatus('stopped');
      return;
    }
    void this.reconnect();
  }

  private uncertainInFlight(): NormalizedResponse | null {
    const record = this.options.requests.incomplete();
    if (!record) return null;
    return this.options.requests.cancel(record.requestId, 'uncertain');
  }

  /** Reconnect with exponential backoff until the cap or a fatal reason. */
  async reconnect(): Promise<void> {
    if (this.reconnecting) return;
    this.reconnecting = true;
    const max = this.options.maxReconnectAttempts ?? Number.POSITIVE_INFINITY;
    const delay = this.options.delay ?? ((ms: number) => abortableDelay(ms));
    while (!this.stopped) {
      if (this.backoff.attempts >= max) {
        this.reconnecting = false;
        this.setStatus('fatal', 'reconnect attempts exhausted');
        return;
      }
      const waitMs = this.backoff.next();
      this.setStatus('reconnecting', this.backoff.describe(this.backoff.attempts - 1));
      try {
        await delay(waitMs);
      } catch {
        this.reconnecting = false;
        return;
      }
      if (this.stopped) {
        this.reconnecting = false;
        return;
      }
      this.connecting = true;
      try {
        this.client.connect();
        return;
      } catch (error) {
        this.connecting = false;
        this.options.logger?.warn('bridge.reconnect_failed', {
          attempt: this.backoff.attempts,
          detail: error instanceof Error ? error.message : String(error),
        });
      }
    }
  }

  /** The reconnect delay a future attempt would use, for the UI's countdown. */
  nextDelayHint(): string {
    return this.backoff.describe();
  }
}
