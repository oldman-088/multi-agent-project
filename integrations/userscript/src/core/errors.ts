// Typed error taxonomy shared by every userscript module.
//
// The eight codes are the SPEC §6 Phase 1.3 list and are identical to
// `BridgeErrorCode` in integrations/browser_bridge/protocol.py, so an error raised
// in the page maps 1:1 onto a bridge error without a translation table.

export type ErrorCode =
  | 'SELECTOR_NOT_FOUND'
  | 'SEND_FAILED'
  | 'GENERATION_TIMEOUT'
  | 'SESSION_EXPIRED'
  | 'RATE_LIMITED'
  | 'USER_ACTION_REQUIRED'
  | 'TOOL_CALL_LIMIT'
  | 'UNCERTAIN_SUBMISSION'
  // Not one of the eight operational codes: versions/handshakes are refused before
  // any page work happens, and the bridge closes the socket with 4425/4426 instead.
  | 'PROTOCOL_UNSUPPORTED'
  | 'SCRIPT_TOO_OLD'
  // Also outside the eight: the bridge asked for something this provider cannot
  // do (an agent-mode command against an adapter that declares no agent mode).
  | 'UNSUPPORTED_COMMAND';

export const ERROR_CODES: readonly ErrorCode[] = [
  'SELECTOR_NOT_FOUND',
  'SEND_FAILED',
  'GENERATION_TIMEOUT',
  'SESSION_EXPIRED',
  'RATE_LIMITED',
  'USER_ACTION_REQUIRED',
  'TOOL_CALL_LIMIT',
  'UNCERTAIN_SUBMISSION',
] as const;

/** Errors after which the request will never produce a usable answer. */
const TERMINAL: readonly ErrorCode[] = [
  'SELECTOR_NOT_FOUND',
  'SEND_FAILED',
  'GENERATION_TIMEOUT',
  'SESSION_EXPIRED',
  'RATE_LIMITED',
  'TOOL_CALL_LIMIT',
  'UNCERTAIN_SUBMISSION',
  'PROTOCOL_UNSUPPORTED',
  'SCRIPT_TOO_OLD',
  'UNSUPPORTED_COMMAND',
];

export interface TypedErrorOptions {
  /** Human-readable, already-redacted detail. Never raw page text. */
  detail?: string;
  /** The selector that failed, when the failure is a selector failure. */
  selector?: string;
  /** The request the error belongs to, when one is in flight. */
  requestId?: string | null;
  /** Underlying cause, kept for the log only. */
  cause?: unknown;
}

/**
 * A typed, serialisable error.
 *
 * Everything the userscript reports to the bridge is one of `ErrorCode`; the
 * message body never carries page text, prompt text, or credentials (SPEC §3.2).
 */
export class NexusError extends Error {
  readonly code: ErrorCode;
  readonly detail: string;
  readonly selector: string | null;
  readonly requestId: string | null;
  /** Underlying cause, kept for the log only (not serialised to the bridge). */
  declare cause?: unknown;

  constructor(code: ErrorCode, options: TypedErrorOptions = {}) {
    super(options.detail ? `${code}: ${options.detail}` : code);
    this.name = 'NexusError';
    this.code = code;
    this.detail = options.detail ?? '';
    this.selector = options.selector ?? null;
    this.requestId = options.requestId ?? null;
    if (options.cause !== undefined) this.cause = options.cause;
  }

  /** True when retrying the same request can never succeed. */
  get terminal(): boolean {
    return TERMINAL.includes(this.code);
  }

  /** Wire representation: only ids, codes, and redacted detail. */
  toJSON(): { code: ErrorCode; detail: string; selector: string | null; request_id: string | null } {
    return {
      code: this.code,
      detail: this.detail,
      selector: this.selector,
      request_id: this.requestId,
    };
  }
}

export function isNexusError(value: unknown): value is NexusError {
  return value instanceof NexusError;
}

/** Normalise anything thrown into a NexusError so callers only handle one shape. */
export function asNexusError(
  value: unknown,
  fallback: ErrorCode = 'SEND_FAILED',
  requestId: string | null = null,
): NexusError {
  if (isNexusError(value)) return value;
  const detail = value instanceof Error ? value.message : String(value);
  return new NexusError(fallback, { detail, requestId, cause: value });
}
