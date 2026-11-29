// The bridge client: one WebSocket to the loopback bridge, and nothing else
// (SPEC §6 Phase 1.3 "bridge client").
//
// Responsibilities, deliberately kept in one place so the request manager never
// touches a socket:
//   - refuse to construct a socket for a non-loopback URL (`security/origin.ts`);
//   - present the protocol version, the paired device identity, the page origin,
//     and the current page state in the first HEARTBEAT;
//   - validate every inbound frame (`security/schema.ts`) and hand only typed
//     frames to the message handler;
//   - expose `send()` that queues frames until the socket is open;
//   - surface close codes as typed reasons (`BridgeCloseReason`).

import { NexusError } from './errors';
import type { Logger } from './logger';
import { validateBridgeUrl } from '../security/origin';
import {
  PROTOCOL_VERSION,
  outboundFrame,
  validateInboundFrame,
  FrameValidationError,
  type InboundFrame,
} from '../security/schema';

/** Close codes the bridge uses (mirror of integrations/browser_bridge/protocol.py). */
export const CLOSE_CODES = {
  INVALID_FRAME: 4400,
  BAD_CREDENTIAL: 4401,
  ORIGIN_REFUSED: 4403,
  NOT_REGISTERED: 4404,
  REVOKED: 4408,
  PROTOCOL_UNSUPPORTED: 4425,
  SCRIPT_TOO_OLD: 4426,
} as const;

export type BridgeCloseReason =
  | 'invalid_frame'
  | 'bad_credential'
  | 'origin_refused'
  | 'not_registered'
  | 'revoked'
  | 'protocol_unsupported'
  | 'script_too_old'
  | 'network'
  | 'client_closed';

/** Close codes after which reconnecting is pointless until the human acts. */
export const FATAL_CLOSE_REASONS: readonly BridgeCloseReason[] = [
  'bad_credential',
  'origin_refused',
  'not_registered',
  'revoked',
  'protocol_unsupported',
  'script_too_old',
];

export function closeReasonFor(code: number): BridgeCloseReason {
  switch (code) {
    case CLOSE_CODES.INVALID_FRAME:
      return 'invalid_frame';
    case CLOSE_CODES.BAD_CREDENTIAL:
      return 'bad_credential';
    case CLOSE_CODES.ORIGIN_REFUSED:
      return 'origin_refused';
    case CLOSE_CODES.NOT_REGISTERED:
      return 'not_registered';
    case CLOSE_CODES.REVOKED:
      return 'revoked';
    case CLOSE_CODES.PROTOCOL_UNSUPPORTED:
      return 'protocol_unsupported';
    case CLOSE_CODES.SCRIPT_TOO_OLD:
      return 'script_too_old';
    case 1000:
      return 'client_closed';
    default:
      return 'network';
  }
}

/** The human-readable consequence shown in the UI per fatal close code. */
export const CLOSE_REASON_LABELS: Record<BridgeCloseReason, string> = {
  invalid_frame: 'The bridge rejected a frame; reconnect.',
  bad_credential: 'The device credential was rejected. Re-pair this browser.',
  origin_refused: 'This page origin is not allowed by the bridge.',
  not_registered: 'This browser is not paired. Enter a pairing code.',
  revoked: 'This device was revoked. Re-pair to continue.',
  protocol_unsupported: 'The bridge and the userscript speak different protocol versions.',
  script_too_old: 'The userscript is too old. Update it from the Connection Manager.',
  network: 'The bridge is unreachable. Is the local bridge running?',
  client_closed: 'Disconnected.',
};

export interface SocketLike {
  readonly readyState: number;
  send(data: string): void;
  close(code?: number, reason?: string): void;
  addEventListener(type: string, listener: (event: never) => void): void;
}

export type SocketFactory = (url: string) => SocketLike;

export const SOCKET_OPEN = 1;

export interface BridgeIdentity {
  deviceId: string;
  deviceToken: string;
  userscriptVersion: string;
  origin: string;
  /** Reported in the first HEARTBEAT: `READY` or `WAITING_FOR_USER`. */
  state?: string;
}

export interface BridgeClientOptions {
  bridgeUrl: string;
  identity: BridgeIdentity;
  logger?: Logger;
  socketFactory?: SocketFactory;
  /** `addEventListener` target for frames once validated. */
  onFrame?: (frame: InboundFrame) => void;
  onOpen?: () => void;
  onClose?: (reason: BridgeCloseReason, code: number) => void;
}

const defaultSocketFactory: SocketFactory = (url) =>
  new WebSocket(url) as unknown as SocketLike;

export class BridgeClient {
  readonly url: string;
  private readonly identity: BridgeIdentity;
  private readonly logger?: Logger;
  private readonly socketFactory: SocketFactory;
  private socket: SocketLike | null = null;
  private socketOpen = false;
  private closedByUs = false;
  private queue: string[] = [];
  private handlers: BridgeClientOptions;

  constructor(options: BridgeClientOptions) {
    // Refuse to touch the network for anything that is not the loopback bridge.
    this.url = validateBridgeUrl(options.bridgeUrl);
    this.identity = options.identity;
    this.logger = options.logger;
    this.socketFactory = options.socketFactory ?? defaultSocketFactory;
    this.handlers = options;
  }

  /** Replace the frame/close handlers (the message handler installs its own). */
  setHandlers(handlers: Partial<BridgeClientOptions>): void {
    this.handlers = { ...this.handlers, ...handlers };
  }

  /** Identity presented at handshake; readable so tests can assert on it. */
  get presentedIdentity(): BridgeIdentity {
    return { ...this.identity };
  }

  get isOpen(): boolean {
    return this.socketOpen;
  }

  get queuedFrameCount(): number {
    return this.queue.length;
  }

  connect(): void {
    // Never stack sockets: a live one wins, and any half-open one is discarded.
    if (this.socket) {
      if (this.socketOpen) return;
      this.socket = null;
    }
    this.closedByUs = false;
    const socket = this.socketFactory(this.url);
    this.socket = socket;

    socket.addEventListener('open', () => {
      this.socketOpen = true;
      this.logger?.info('bridge.socket_open', { url: this.url });
      this.send(
        outboundFrame('HEARTBEAT', {
          device_id: this.identity.deviceId,
          device_token: this.identity.deviceToken,
          userscript_version: this.identity.userscriptVersion,
          origin: this.identity.origin,
          state: this.identity.state ?? 'READY',
        }),
      );
      // Anything queued while the socket was connecting follows the handshake.
      this.flush();
      this.handlers.onOpen?.();
    });

    socket.addEventListener('message', (event: MessageEvent) => {
      const data = (event as MessageEvent).data;
      let frame: InboundFrame | null;
      try {
        frame = validateInboundFrame(data);
      } catch (error) {
        const detail = error instanceof FrameValidationError ? error.reason : 'unparseable frame';
        this.logger?.warn('bridge.frame_rejected', { detail });
        return;
      }
      if (frame === null) {
        this.logger?.debug('bridge.frame_ignored', {});
        return;
      }
      this.handlers.onFrame?.(frame);
    });

    socket.addEventListener('close', (event: CloseEvent) => {
      const code = (event as CloseEvent).code ?? 1006;
      const reason = closeReasonFor(code);
      this.socketOpen = false;
      this.socket = null;
      this.resetQueue();
      this.logger?.info('bridge.socket_closed', {
        code,
        reason,
        by_client: this.closedByUs,
      });
      this.handlers.onClose?.(reason, code);
    });

    socket.addEventListener('error', () => {
      this.logger?.warn('bridge.socket_error', {});
    });
  }

  /** Send a frame; queues while the socket is still connecting. */
  send(frame: ReturnType<typeof outboundFrame>): void {
    const payload = JSON.stringify({ ...frame, protocol_version: PROTOCOL_VERSION });
    if (this.socket && this.socketOpen) {
      this.socket.send(payload);
      return;
    }
    this.queue.push(payload);
  }

  /** Flush the queue once the socket opens (called by `connect()` implicitly). */
  flush(): void {
    if (!this.socket || !this.socketOpen) return;
    const pending = this.queue;
    this.queue = [];
    for (const payload of pending) this.socket.send(payload);
  }

  /** Drop queued frames that belong to a socket that no longer exists. */
  resetQueue(): void {
    this.queue = [];
  }

  close(code = 1000, reason = 'client closing'): void {
    this.closedByUs = true;
    this.socketOpen = false;
    const socket = this.socket;
    this.socket = null;
    socket?.close(code, reason);
  }
}

/** Wrap a policy failure so a caller can distinguish it from a network failure. */
export function asBridgeClientError(error: unknown): NexusError {
  if (error instanceof NexusError) return error;
  const detail = error instanceof Error ? error.message : String(error);
  return new NexusError('PROTOCOL_UNSUPPORTED', { detail, cause: error });
}
